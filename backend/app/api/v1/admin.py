"""Super Admin API endpoints for Executive Control, AI Credentials, FinOps, and Auditing."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import List, Optional

from backend.app.adapters.token_router_client import token_router_client
from backend.app.api.admin_deps import require_admin_role, require_admin_user
from backend.app.core.config import settings
from backend.app.db.session import get_db_session
from backend.app.models.admin import (
    AdminAuditLog,
    AdminControlSettings,
    AdminRole,
    AdminUserRole,
    FinancialInvoice,
    TokenCostLedger,
)
from backend.app.models.assistant import Assistant
from backend.app.models.auth import SubscriptionTier, User
from backend.app.models.billing import (
    BillingOrder,
    BillingPayment,
    BillingPlan,
    BillingSubscription,
    OrderStatus,
    PaymentProviderConfig,
    PaymentStatus,
)
from backend.app.models.project import Document, KnowledgeSource
from backend.app.schemas.admin import (
    AdminAccessResponse,
    AdminAuditLogResponse,
    AdminControlSettingsResponse,
    AdminControlSettingsUpdate,
    AdminUserStatusUpdate,
    FinOpsSummaryResponse,
    SubscriptionTierCreate,
    SubscriptionTierResponse,
    SubscriptionTierUpdate,
    SystemMetricsResponse,
)
from backend.app.schemas.billing import (
    AdminSubscriptionAdjustmentRequest,
    ManualPaymentReviewRequest,
    PlanCreateRequest,
    PlanResponse,
    PlanUpdateRequest,
    ProviderConfigResponse,
)
from backend.app.services.billing_engine import billing_engine
from backend.app.services.public_rate_limiter import PublicRateLimiter
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/admin", tags=["Super Admin Control Center"])


@router.get("/access", response_model=AdminAccessResponse)
async def get_admin_access(
    current_admin: User = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db_session),
) -> AdminAccessResponse:
    from backend.app.api.admin_deps import _is_email_admin

    if current_admin.is_superuser or _is_email_admin(current_admin.email):
        return AdminAccessResponse(is_admin=True, role=AdminRole.SUPER_ADMIN.value)

    role_assignment = (
        await db.execute(select(AdminUserRole).where(AdminUserRole.user_id == current_admin.id))
    ).scalar_one_or_none()
    if role_assignment is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required.")
    return AdminAccessResponse(is_admin=True, role=role_assignment.role)


async def _get_control_settings(db: AsyncSession) -> AdminControlSettings:
    settings = (await db.execute(select(AdminControlSettings).where(AdminControlSettings.id == 1))).scalar_one_or_none()
    if settings is None:
        settings = AdminControlSettings(id=1)
        db.add(settings)
        await db.commit()
        await db.refresh(settings)
    return settings


@router.get("/operations/settings", response_model=AdminControlSettingsResponse)
async def get_admin_control_settings(
    current_admin: User = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db_session),
) -> AdminControlSettings:
    return await _get_control_settings(db)


@router.patch("/operations/settings", response_model=AdminControlSettingsResponse)
async def update_admin_control_settings(
    payload: AdminControlSettingsUpdate,
    current_admin: User = Depends(require_admin_role([AdminRole.SUPER_ADMIN])),
    db: AsyncSession = Depends(get_db_session),
) -> AdminControlSettings:
    settings = await _get_control_settings(db)
    updates = payload.model_dump(exclude_unset=True)
    before = {key: getattr(settings, key) for key in updates}
    for key, value in updates.items():
        setattr(settings, key, value)
    settings.updated_by = current_admin.id

    audit = AdminAuditLog(
        actor_id=current_admin.id,
        actor_email=current_admin.email,
        action="admin.operations.settings_updated",
        target_entity="admin_control_settings",
        target_id="1",
        details={"before": before, "after": updates},
    )
    db.add(audit)
    await db.commit()
    await db.refresh(settings)
    return settings


@router.get("/metrics", response_model=SystemMetricsResponse)
async def get_system_metrics(
    current_admin: User = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Aggregates executive telemetry and system KPIs across persisted database entities."""
    # Count totals
    total_users = (await db.execute(select(func.count(User.id)))).scalar() or 0
    active_users = (await db.execute(select(func.count(User.id)).where(User.is_active.is_(True)))).scalar() or 0
    total_assistants = (await db.execute(select(func.count(Assistant.id)))).scalar() or 0
    total_sources = (await db.execute(select(func.count(KnowledgeSource.id)))).scalar() or 0
    total_documents = (await db.execute(select(func.count(Document.id)))).scalar() or 0

    # Token and AI Cost ledger metrics
    tokens_res = (await db.execute(select(func.sum(TokenCostLedger.total_tokens)))).scalar() or 0
    now = datetime.now(UTC)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    cost_res = float(
        (
            await db.execute(
                select(func.sum(TokenCostLedger.cost_usd)).where(TokenCostLedger.created_at >= month_start)
            )
        ).scalar()
        or 0.0
    )

    # Current recurring revenue is based on active user subscriptions
    revenue_res = float(
        (
            await db.execute(
                select(func.sum(BillingPlan.monthly_price))
                .join(BillingSubscription, BillingSubscription.plan_id == BillingPlan.id)
                .where(BillingSubscription.status == "active")
            )
        ).scalar()
        or 0.0
    )

    # Calculate Gross Margin
    gross_margin = 0.0
    if revenue_res > 0:
        gross_margin = ((revenue_res - cost_res) / revenue_res) * 100.0

    router_health = (
        await token_router_client.check_health() if token_router_client.is_configured else {"status": "unconfigured"}
    )
    router_healthy = router_health.get("status") in ("ready", "ok", "healthy")
    control_settings = (
        await db.execute(select(AdminControlSettings).where(AdminControlSettings.id == 1))
    ).scalar_one_or_none()
    if not token_router_client.is_configured:
        system_health = "unconfigured"
    elif not router_healthy or (control_settings and control_settings.emergency_stop):
        system_health = "degraded"
    else:
        system_health = "configured"

    return SystemMetricsResponse(
        total_users=total_users,
        active_users=active_users,
        total_assistants=total_assistants,
        total_sources=total_sources,
        total_documents=total_documents,
        total_tokens_consumed=tokens_res,
        total_ai_spend_usd=cost_res,
        monthly_recurring_revenue_usd=revenue_res,
        gross_margin_pct=round(gross_margin, 1),
        system_health=system_health,
    )


# --- Token Router Status ---


@router.get("/token-router/status")
async def get_token_router_status(
    current_admin: User = Depends(require_admin_user),
):
    """Returns live Token Router connection and health status."""
    return await token_router_client.get_status()


# --- FinOps & Audit Trails ---


@router.get("/finops/summary", response_model=FinOpsSummaryResponse)
async def get_finops_summary(
    current_admin: User = Depends(
        require_admin_role([AdminRole.SUPER_ADMIN, AdminRole.PLATFORM_ADMIN, AdminRole.FINANCE_ADMIN])
    ),
    db: AsyncSession = Depends(get_db_session),
):
    """Provides consolidated FinOps economics, provider cost breakdown, and gross margin."""
    total_rev = float(
        (
            await db.execute(select(func.sum(FinancialInvoice.amount_usd)).where(FinancialInvoice.status == "paid"))
        ).scalar()
        or 0.0
    )
    total_cost = float((await db.execute(select(func.sum(TokenCostLedger.cost_usd)))).scalar() or 0.0)
    profit = total_rev - total_cost
    margin = (profit / total_rev * 100.0) if total_rev > 0 else 0.0

    # Costs by provider
    p_costs = await db.execute(
        select(TokenCostLedger.provider_name, func.sum(TokenCostLedger.cost_usd)).group_by(
            TokenCostLedger.provider_name
        )
    )
    cost_by_provider = {p: float(c or 0.0) for p, c in p_costs.fetchall()}

    # Costs by model
    m_costs = await db.execute(
        select(TokenCostLedger.model_name, func.sum(TokenCostLedger.cost_usd)).group_by(TokenCostLedger.model_name)
    )
    cost_by_model = {m: float(c or 0.0) for m, c in m_costs.fetchall()}

    # Tokens by provider
    p_tokens = await db.execute(
        select(TokenCostLedger.provider_name, func.sum(TokenCostLedger.total_tokens)).group_by(
            TokenCostLedger.provider_name
        )
    )
    tokens_by_provider = {p: int(t or 0) for p, t in p_tokens.fetchall()}

    return FinOpsSummaryResponse(
        total_revenue_usd=total_rev,
        total_cost_usd=total_cost,
        gross_profit_usd=profit,
        gross_margin_pct=round(margin, 1),
        cost_by_provider=cost_by_provider,
        cost_by_model=cost_by_model,
        tokens_by_provider=tokens_by_provider,
    )


@router.get("/audit-logs", response_model=List[AdminAuditLogResponse])
async def list_audit_logs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    q: str | None = Query(None, max_length=255),
    current_admin: User = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Retrieves immutable admin operational audit trails with pagination and filtering."""
    conditions = []
    if q and q.strip():
        term = f"%{q.strip()}%"
        conditions.append(
            AdminAuditLog.action.ilike(term)
            | AdminAuditLog.actor_email.ilike(term)
            | AdminAuditLog.target_entity.ilike(term)
        )
    stmt = (
        select(AdminAuditLog).where(*conditions).order_by(AdminAuditLog.created_at.desc()).limit(limit).offset(offset)
    )
    res = await db.execute(stmt)
    return res.scalars().all()


# ==============================================================================
# SUBSCRIPTION TIERS CRUD
# ==============================================================================


@router.get("/tiers", response_model=List[SubscriptionTierResponse])
async def list_subscription_tiers(
    current_admin: User = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db_session),
):
    """List all subscription tiers in the system."""
    res = await db.execute(select(SubscriptionTier).order_by(SubscriptionTier.monthly_price.asc()))
    return res.scalars().all()


@router.post("/tiers", response_model=SubscriptionTierResponse, status_code=status.HTTP_201_CREATED)
async def create_subscription_tier(
    payload: SubscriptionTierCreate,
    current_admin: User = Depends(require_admin_role([AdminRole.SUPER_ADMIN])),
    db: AsyncSession = Depends(get_db_session),
):
    """Create a new subscription tier with quota limits."""
    existing = await db.execute(select(SubscriptionTier).where(SubscriptionTier.name == payload.name))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Subscription tier '{payload.name}' already exists.",
        )

    tier = SubscriptionTier(
        name=payload.name,
        monthly_price=payload.monthly_price,
        max_assistants=payload.max_assistants,
        max_monthly_messages=payload.max_monthly_messages,
        max_storage_mb=payload.max_storage_mb,
    )
    db.add(tier)
    await db.commit()
    await db.refresh(tier)
    return tier


@router.get("/tiers/{tier_id}", response_model=SubscriptionTierResponse)
async def get_subscription_tier(
    tier_id: uuid.UUID,
    current_admin: User = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Fetch a single subscription tier by ID."""
    res = await db.execute(select(SubscriptionTier).where(SubscriptionTier.id == tier_id))
    tier = res.scalar_one_or_none()
    if not tier:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription tier not found.")
    return tier


@router.patch("/tiers/{tier_id}", response_model=SubscriptionTierResponse)
async def update_subscription_tier(
    tier_id: uuid.UUID,
    payload: SubscriptionTierUpdate,
    current_admin: User = Depends(require_admin_role([AdminRole.SUPER_ADMIN])),
    db: AsyncSession = Depends(get_db_session),
):
    """Update subscription tier parameters."""
    res = await db.execute(select(SubscriptionTier).where(SubscriptionTier.id == tier_id))
    tier = res.scalar_one_or_none()
    if not tier:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription tier not found.")

    update_data = payload.model_dump(exclude_unset=True)
    for field, val in update_data.items():
        setattr(tier, field, val)

    await db.commit()
    await db.refresh(tier)
    return tier


@router.delete("/tiers/{tier_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_subscription_tier(
    tier_id: uuid.UUID,
    current_admin: User = Depends(require_admin_role([AdminRole.SUPER_ADMIN])),
    db: AsyncSession = Depends(get_db_session),
):
    """Delete a subscription tier."""
    res = await db.execute(select(SubscriptionTier).where(SubscriptionTier.id == tier_id))
    tier = res.scalar_one_or_none()
    if not tier:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription tier not found.")

    await db.delete(tier)
    await db.commit()
    return None


# --- Super Admin Mission Control: Users, Stats & Global Activity Ledger ---


class AdminUserItemResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: Optional[str] = None
    is_active: bool
    is_superuser: bool
    is_verified: bool
    assistants_count: int = 0
    created_at: datetime


class AdminActivityItemResponse(BaseModel):
    id: uuid.UUID
    actor_email: Optional[str] = None
    action: str
    description: str
    resource_type: str
    created_at: datetime


@router.get("/stats")
async def get_mission_control_stats(
    current_admin: User = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Real mission-critical metrics for the Super Admin Command Center."""
    from backend.app.models.assistant import Message

    # 1. Total Active Users
    active_users = (await db.execute(select(func.count(User.id)).where(User.is_active.is_(True)))).scalar() or 0
    total_users = (await db.execute(select(func.count(User.id)))).scalar() or 0

    # 2. Total Documents Vectorized (Storage footprint)
    total_docs = (await db.execute(select(func.count(Document.id)))).scalar() or 0
    total_bytes = (await db.execute(select(func.sum(Document.file_size_bytes)))).scalar() or 0

    # 3. Total API Tokens Burned
    total_tokens = (await db.execute(select(func.sum(TokenCostLedger.total_tokens)))).scalar() or 0
    total_ai_spend = float((await db.execute(select(func.sum(TokenCostLedger.cost_usd)))).scalar() or 0.0)

    # 4. Total Queries Answered
    total_queries = (await db.execute(select(func.count(Message.id)).where(Message.role == "assistant"))).scalar() or 0

    return {
        "active_users": active_users,
        "total_users": total_users,
        "total_documents_vectorized": total_docs,
        "total_storage_bytes": total_bytes,
        "total_tokens_burned": total_tokens,
        "total_ai_spend_usd": total_ai_spend,
        "total_queries_answered": total_queries,
        "public_rate_limiting": {
            "enabled": settings.PUBLIC_RATE_LIMIT_ENABLED,
            "chat_per_ip_per_minute": settings.PUBLIC_CHAT_IP_LIMIT,
            "chat_per_deployment_per_minute": settings.PUBLIC_CHAT_DEPLOYMENT_LIMIT,
            **PublicRateLimiter.snapshot(),
        },
    }


@router.get("/users", response_model=List[AdminUserItemResponse])
async def list_admin_users(
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    q: str | None = Query(None, max_length=255),
    current_admin: User = Depends(require_admin_role([AdminRole.SUPER_ADMIN, AdminRole.PLATFORM_ADMIN])),
    db: AsyncSession = Depends(get_db_session),
):
    """Data-dense listing of platform users with membership counts and activity status."""
    stmt = (
        select(User, func.count(Assistant.id).label("ast_count"))
        .outerjoin(Assistant, Assistant.user_id == User.id)
        .where(
            *([User.email.ilike(f"%{q.strip()}%") | User.full_name.ilike(f"%{q.strip()}%")] if q and q.strip() else [])
        )
        .group_by(User.id)
        .order_by(User.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await db.execute(stmt)).all()

    items = []
    for user_obj, ast_count in rows:
        items.append(
            AdminUserItemResponse(
                id=user_obj.id,
                email=user_obj.email,
                full_name=user_obj.full_name,
                is_active=user_obj.is_active,
                is_superuser=user_obj.is_superuser,
                is_verified=user_obj.is_verified,
                assistants_count=ast_count or 0,
                created_at=user_obj.created_at,
            )
        )
    return items


@router.patch("/users/{user_id}/status")
async def toggle_user_status(
    user_id: uuid.UUID,
    payload: AdminUserStatusUpdate,
    current_admin: User = Depends(require_admin_role([AdminRole.SUPER_ADMIN])),
    db: AsyncSession = Depends(get_db_session),
):
    """Suspend or activate a user account."""
    is_active = payload.is_active
    user_res = await db.execute(select(User).where(User.id == user_id))
    user_obj = user_res.scalar_one_or_none()
    if not user_obj:
        raise HTTPException(status_code=404, detail="User not found.")
    if user_obj.id == current_admin.id and not is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You cannot deactivate your own account.")
    if user_obj.is_superuser and user_obj.is_active and not is_active:
        active_superusers = (
            await db.execute(select(func.count(User.id)).where(User.is_superuser.is_(True), User.is_active.is_(True)))
        ).scalar() or 0
        if active_superusers <= 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The last active superuser cannot be deactivated.",
            )

    user_obj.is_active = is_active

    audit = AdminAuditLog(
        actor_id=current_admin.id,
        actor_email=current_admin.email,
        action="user.suspend" if not is_active else "user.activate",
        target_entity="user",
        target_id=str(user_obj.id),
        details={"email": user_obj.email, "is_active": is_active},
    )
    db.add(audit)
    await db.commit()
    return {"status": "success", "user_id": str(user_obj.id), "is_active": is_active}


@router.get("/activity", response_model=List[AdminActivityItemResponse])
async def list_global_activity_ledger(
    limit: int = 50,
    current_admin: User = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Global Activity Ledger displaying real-time system events."""
    from backend.app.models.audit import AuditEvent

    stmt = (
        select(AuditEvent, User.email)
        .outerjoin(User, User.id == AuditEvent.user_id)
        .order_by(AuditEvent.created_at.desc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()

    items = []
    for event, user_email in rows:
        action_name = event.action
        desc = f"Action {action_name} executed on {event.resource_type}"
        if event.details:
            details_str = ", ".join([f"{k}: {v}" for k, v in event.details.items() if k != "password"])
            if details_str:
                desc = f"{action_name} ({details_str})"

        items.append(
            AdminActivityItemResponse(
                id=event.id,
                actor_email=user_email or "System / Anonymous",
                action=event.action,
                description=desc,
                resource_type=event.resource_type,
                created_at=event.created_at,
            )
        )
    return items


# =========================================================================
# FINANCIAL CONTROL CENTER ENDPOINTS (B2B SaaS BILLING & RAMPEX ENGINE)
# =========================================================================


@router.get("/financial/analytics")
async def get_financial_analytics(
    current_admin: User = Depends(
        require_admin_role([AdminRole.SUPER_ADMIN, AdminRole.PLATFORM_ADMIN, AdminRole.FINANCE_ADMIN])
    ),
    db: AsyncSession = Depends(get_db_session),
):
    """Aggregate actual real financial records from the database."""
    return await billing_engine.get_admin_financial_analytics(db)


@router.get("/financial/plans", response_model=List[PlanResponse])
async def list_admin_plans(
    current_admin: User = Depends(
        require_admin_role([AdminRole.SUPER_ADMIN, AdminRole.PLATFORM_ADMIN, AdminRole.FINANCE_ADMIN])
    ),
    db: AsyncSession = Depends(get_db_session),
):
    """List all billing plans including private and inactive tiers."""
    plans = await billing_engine.list_plans(db, public_only=False)
    return [
        PlanResponse(
            id=p.id,
            code=p.code,
            name=p.name,
            description=p.description,
            monthly_price=float(p.monthly_price),
            yearly_price=float(p.yearly_price),
            currency=p.currency,
            is_active=p.is_active,
            is_recommended=p.is_recommended,
            sort_order=p.sort_order,
            max_assistants=p.max_assistants,
            max_documents=p.max_documents,
            max_chat_turns_monthly=p.max_chat_turns_monthly,
            max_storage_mb=p.max_storage_mb,
            max_file_size_mb=p.max_file_size_mb,
            allowed_models=p.allowed_models,
            features=p.features,
            allow_custom_branding=p.allow_custom_branding,
            allow_api_access=p.allow_api_access,
        )
        for p in plans
    ]


@router.post("/financial/plans", response_model=PlanResponse)
async def create_admin_plan(
    payload: PlanCreateRequest,
    current_admin: User = Depends(require_admin_role([AdminRole.SUPER_ADMIN, AdminRole.FINANCE_ADMIN])),
    db: AsyncSession = Depends(get_db_session),
):
    """Create a new commercial billing plan."""
    existing = await billing_engine.get_plan_by_code(db, payload.code)
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Plan code '{payload.code}' already exists")

    plan = BillingPlan(**payload.model_dump())
    db.add(plan)

    audit = AdminAuditLog(
        actor_id=current_admin.id,
        actor_email=current_admin.email,
        action="billing.plan_create",
        target_entity="billing_plan",
        target_id=payload.code,
        details=payload.model_dump(mode="json"),
    )
    db.add(audit)
    await db.commit()
    await db.refresh(plan)

    return PlanResponse(
        id=plan.id,
        code=plan.code,
        name=plan.name,
        description=plan.description,
        monthly_price=float(plan.monthly_price),
        yearly_price=float(plan.yearly_price),
        currency=plan.currency,
        is_active=plan.is_active,
        is_recommended=plan.is_recommended,
        sort_order=plan.sort_order,
        max_assistants=plan.max_assistants,
        max_documents=plan.max_documents,
        max_chat_turns_monthly=plan.max_chat_turns_monthly,
        max_storage_mb=plan.max_storage_mb,
        max_file_size_mb=plan.max_file_size_mb,
        allowed_models=plan.allowed_models,
        features=plan.features,
        allow_custom_branding=plan.allow_custom_branding,
        allow_api_access=plan.allow_api_access,
    )


@router.put("/financial/plans/{plan_id}", response_model=PlanResponse)
async def update_admin_plan(
    plan_id: uuid.UUID,
    payload: PlanUpdateRequest,
    current_admin: User = Depends(require_admin_role([AdminRole.SUPER_ADMIN, AdminRole.FINANCE_ADMIN])),
    db: AsyncSession = Depends(get_db_session),
):
    """Update dynamic plan limits, pricing, and capabilities."""
    plan = await billing_engine.get_plan_by_id(db, plan_id)
    if not plan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found")

    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(plan, field, value)

    audit = AdminAuditLog(
        actor_id=current_admin.id,
        actor_email=current_admin.email,
        action="billing.plan_update",
        target_entity="billing_plan",
        target_id=str(plan.id),
        details=update_data,
    )
    db.add(audit)
    await db.commit()
    await db.refresh(plan)

    return PlanResponse(
        id=plan.id,
        code=plan.code,
        name=plan.name,
        description=plan.description,
        monthly_price=float(plan.monthly_price),
        yearly_price=float(plan.yearly_price),
        currency=plan.currency,
        is_active=plan.is_active,
        is_recommended=plan.is_recommended,
        sort_order=plan.sort_order,
        max_assistants=plan.max_assistants,
        max_documents=plan.max_documents,
        max_chat_turns_monthly=plan.max_chat_turns_monthly,
        max_storage_mb=plan.max_storage_mb,
        max_file_size_mb=plan.max_file_size_mb,
        allowed_models=plan.allowed_models,
        features=plan.features,
        allow_custom_branding=plan.allow_custom_branding,
        allow_api_access=plan.allow_api_access,
    )


@router.get("/financial/subscriptions")
async def list_admin_subscriptions(
    limit: int = 50,
    offset: int = 0,
    current_admin: User = Depends(
        require_admin_role([AdminRole.SUPER_ADMIN, AdminRole.PLATFORM_ADMIN, AdminRole.FINANCE_ADMIN])
    ),
    db: AsyncSession = Depends(get_db_session),
):
    """List customer subscriptions with user details."""
    stmt = (
        select(BillingSubscription, User.email.label("user_email"), BillingPlan.name.label("plan_name"))
        .join(User, BillingSubscription.user_id == User.id)
        .join(BillingPlan, BillingSubscription.plan_id == BillingPlan.id)
        .order_by(BillingSubscription.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await db.execute(stmt)).all()
    return [
        {
            "id": str(sub.id),
            "user_id": str(sub.user_id),
            "user_email": u_email,
            "plan_name": p_name,
            "status": sub.status,
            "billing_cycle": sub.billing_cycle,
            "current_period_start": sub.current_period_start.isoformat(),
            "current_period_end": sub.current_period_end.isoformat(),
            "cancel_at_period_end": sub.cancel_at_period_end,
            "created_at": sub.created_at.isoformat(),
        }
        for sub, u_email, p_name in rows
    ]


@router.post("/financial/subscriptions/{subscription_id}/adjust")
async def adjust_admin_subscription(
    subscription_id: uuid.UUID,
    payload: AdminSubscriptionAdjustmentRequest,
    current_admin: User = Depends(require_admin_role([AdminRole.SUPER_ADMIN, AdminRole.FINANCE_ADMIN])),
    db: AsyncSession = Depends(get_db_session),
):
    """Controlled manual subscription adjustment with immutable audit record."""
    stmt = select(BillingSubscription).where(BillingSubscription.id == subscription_id)
    sub = (await db.execute(stmt)).scalar_one_or_none()
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found")

    new_plan = await billing_engine.get_plan_by_code(db, payload.target_plan_code)
    if not new_plan:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"Plan '{payload.target_plan_code}' not found"
        )

    sub.plan_id = new_plan.id
    if payload.extend_days:
        sub.current_period_end = sub.current_period_end + timedelta(days=payload.extend_days)

    # Synchronize entitlements
    from backend.app.services.metering import metering_service

    ent = await metering_service.get_or_create_entitlements(db, sub.user_id)
    ent.plan_tier = new_plan.code
    ent.max_assistants = new_plan.max_assistants
    ent.max_knowledge_sources = new_plan.max_knowledge_sources
    ent.monthly_chat_turns_limit = new_plan.max_chat_turns_monthly
    ent.max_storage_mb = new_plan.max_storage_mb

    audit = AdminAuditLog(
        actor_id=current_admin.id,
        actor_email=current_admin.email,
        action="billing.subscription_manual_adjustment",
        target_entity="billing_subscription",
        target_id=str(sub.id),
        details={"target_plan": new_plan.code, "extend_days": payload.extend_days, "reason": payload.reason},
    )
    db.add(audit)
    await db.commit()
    return {"status": "success", "message": "Subscription adjusted successfully"}


@router.get("/financial/transactions")
async def list_admin_transactions(
    limit: int = 50,
    offset: int = 0,
    status_filter: Optional[str] = None,
    current_admin: User = Depends(
        require_admin_role([AdminRole.SUPER_ADMIN, AdminRole.PLATFORM_ADMIN, AdminRole.FINANCE_ADMIN])
    ),
    db: AsyncSession = Depends(get_db_session),
):
    """Search and filter transactions with full cryptocurrency settlement details."""
    query = (
        select(
            BillingPayment,
            BillingOrder.order_number,
            User.email.label("user_email"),
            BillingPlan.name.label("plan_name"),
        )
        .join(BillingOrder, BillingPayment.order_id == BillingOrder.id)
        .join(User, BillingOrder.user_id == User.id)
        .join(BillingPlan, BillingOrder.plan_id == BillingPlan.id)
        .order_by(BillingPayment.created_at.desc())
    )
    if status_filter:
        query = query.where(BillingPayment.status == status_filter.lower().strip())
    query = query.limit(limit).offset(offset)

    rows = (await db.execute(query)).all()
    return [
        {
            "id": str(p.id),
            "order_number": ord_num,
            "user_email": ws_name,
            "plan_name": pl_name,
            "provider": p.provider,
            "provider_payment_id": p.provider_payment_id,
            "amount": float(p.amount),
            "currency": p.currency,
            "received_amount": float(p.received_amount) if p.received_amount else None,
            "received_currency": p.received_currency,
            "payout_amount": float(p.payout_amount) if p.payout_amount else None,
            "payout_currency": p.payout_currency,
            "status": p.status,
            "blockchain_txid": p.blockchain_txid,
            "payment_url": p.payment_url,
            "payment_address": p.payment_address,
            "paid_at": p.paid_at.isoformat() if p.paid_at else None,
            "created_at": p.created_at.isoformat(),
            "review_reason": p.review_reason,
        }
        for p, ord_num, ws_name, pl_name in rows
    ]


@router.post("/financial/transactions/{payment_id}/review")
async def review_payment_transaction(
    payment_id: uuid.UUID,
    payload: ManualPaymentReviewRequest,
    current_admin: User = Depends(require_admin_role([AdminRole.SUPER_ADMIN, AdminRole.FINANCE_ADMIN])),
    db: AsyncSession = Depends(get_db_session),
):
    """Support exceptional manual review cases (underpaid, disputes) with audit logs."""
    p_stmt = select(BillingPayment).where(BillingPayment.id == payment_id)
    payment = (await db.execute(p_stmt)).scalar_one_or_none()
    if not payment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")

    action = payload.action.lower().strip()
    if action == "approve":
        payment.status = PaymentStatus.COMPLETED.value
        payment.resolved_by = current_admin.id
        payment.resolved_at = datetime.now(UTC)
        payment.order.status = OrderStatus.PAID.value
        await billing_engine.activate_subscription_for_order(db, payment.order, payment)
    elif action == "reject":
        payment.status = PaymentStatus.FAILED.value
        payment.resolved_by = current_admin.id
        payment.resolved_at = datetime.now(UTC)
        payment.order.status = OrderStatus.FAILED.value
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Action must be 'approve' or 'reject'")

    audit = AdminAuditLog(
        actor_id=current_admin.id,
        actor_email=current_admin.email,
        action=f"billing.payment_{action}",
        target_entity="billing_payment",
        target_id=str(payment.id),
        details={"notes": payload.notes, "previous_status": payment.status},
    )
    db.add(audit)
    await db.commit()
    return {"status": "success", "new_status": payment.status}


@router.get("/financial/providers/rampex", response_model=ProviderConfigResponse)
async def get_rampex_provider_settings(
    current_admin: User = Depends(require_admin_role([AdminRole.SUPER_ADMIN, AdminRole.PLATFORM_ADMIN])),
    db: AsyncSession = Depends(get_db_session),
):
    """View Rampex gateway configuration status with masked secrets."""
    stmt = select(PaymentProviderConfig).where(PaymentProviderConfig.provider_name == "rampex")
    cfg = (await db.execute(stmt)).scalar_one_or_none()

    key_prefix = (
        cfg.key_prefix
        if cfg and cfg.key_prefix
        else (settings.RAMPEX_API_KEY[:10] + "..." + settings.RAMPEX_API_KEY[-4:] if settings.RAMPEX_API_KEY else None)
    )
    is_enabled = cfg.is_enabled if cfg else settings.RAMPEX_ENABLED
    base_url = cfg.api_base_url if cfg else settings.RAMPEX_API_BASE_URL
    status_str = cfg.verification_status if cfg else ("active" if settings.RAMPEX_API_KEY else "untested")

    return ProviderConfigResponse(
        provider_name="rampex",
        display_name="Rampex Payment Gateway",
        is_enabled=is_enabled,
        api_base_url=base_url,
        key_prefix=key_prefix,
        wallet_address=settings.RAMPEX_WALLET_ADDRESS,
        supported_currencies=["USD", "EUR", "GBP", "USDC", "USDT"],
        verification_status=status_str,
        last_verified_at=cfg.last_verified_at.isoformat() if cfg and cfg.last_verified_at else None,
    )


@router.post("/financial/providers/rampex/test-connection")
async def test_rampex_connection(
    current_admin: User = Depends(require_admin_role([AdminRole.SUPER_ADMIN, AdminRole.PLATFORM_ADMIN])),
    db: AsyncSession = Depends(get_db_session),
):
    """Perform real connectivity test against Rampex /api-validate-key."""
    provider = billing_engine.get_provider("rampex")
    res = await provider.validate_credentials()
    return res
