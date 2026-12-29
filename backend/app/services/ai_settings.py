"""Which model does what. Only admins can see or change this."""

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import lifecycle
from app.config import get_settings
from app.errors import AppError
from app.llm.catalog import CATALOG, TASKS
from app.llm.gateway import spending
from app.llm.providers import configured
from app.models import AiUsage, ModelSetting, ProviderHealth, User
from app.schemas import AiSettingsOut, ModelChoice, ModelOut, ProviderOut, SpendOut, TaskSettingOut


def view(db: Session) -> AiSettingsOut:
    settings = get_settings()
    rows = {row.task: row for row in db.scalars(select(ModelSetting))}
    health = {row.provider: row for row in db.scalars(select(ProviderHealth))}
    paused = set(
        db.scalars(select(ProviderHealth.provider).where(ProviderHealth.paused_until > func.now())).all()
    )
    today, total = spending(db)
    guessed = db.scalar(select(func.sum(AiUsage.cost_usd)).where(AiUsage.outcome == "unknown")) or Decimal(0)
    return AiSettingsOut(
        tasks=[TaskSettingOut.model_validate(rows[task]) for task in TASKS if task in rows],
        models=[
            ModelOut(
                id=name,
                provider=info.provider,
                input_price=float(info.input_price),
                output_price=float(info.output_price),
                efforts=list(info.efforts),
            )
            for name, info in CATALOG.items()
        ],
        providers=[
            ProviderOut(
                name=name,
                has_key=configured(name),
                failures=health[name].failures if name in health else 0,
                last_error=health[name].last_error if name in health else None,
                paused_until=health[name].paused_until if name in paused else None,
            )
            for name in dict.fromkeys(info.provider for info in CATALOG.values())
        ],
        spend=SpendOut(
            today_usd=float(today),
            daily_cap_usd=float(settings.ai_daily_cap_usd),
            total_usd=float(total),
            total_cap_usd=float(settings.ai_total_cap_usd),
            estimated_usd=float(guessed),
        ),
        simulated=settings.simulate_llm,
    )


def _refuse(field: str, message: str) -> AppError:
    return AppError(
        "MODEL_NOT_ALLOWED",
        message,
        status=422,
        stage="settings",
        fields=[{"field": field, "message": message}],
    )


def _check(model: str | None, effort: str | None, prefix: str) -> None:
    if model not in CATALOG:
        raise _refuse(f"{prefix}model", "Choose a model from the list.")
    if effort not in CATALOG[model].efforts:
        raise _refuse(f"{prefix}effort", "Choose an effort this model supports.")


def change(db: Session, admin: User, task: str, choice: ModelChoice) -> AiSettingsOut:
    row = db.get(ModelSetting, task, with_for_update=True) if task in TASKS else None
    if row is None:
        raise AppError("TASK_NOT_FOUND", "There is no such setting.", status=404, stage="settings")
    _check(choice.model, choice.effort, "")
    if not configured(CATALOG[choice.model].provider):
        raise _refuse("model", "This provider has no API key yet, so its models can only be a backup.")
    if choice.fallback_model or choice.fallback_effort:
        _check(choice.fallback_model, choice.fallback_effort, "fallback_")
        if CATALOG[choice.fallback_model].provider == CATALOG[choice.model].provider:
            raise _refuse("fallback_model", "Choose another provider, or both could be down together.")
    before = ModelChoice.model_validate(row, from_attributes=True).model_dump()
    after = choice.model_dump() | {
        "fallback_model": choice.fallback_model or None,
        "fallback_effort": choice.fallback_effort or None,
    }
    if after != before:
        for name, value in after.items():
            setattr(row, name, value)
        row.provider = CATALOG[choice.model].provider
        row.updated_at = func.now()
        lifecycle.record(
            db,
            "settings.model_changed",
            actor_id=admin.id,
            details={"task": task, "before": before, "after": after},
        )
        db.commit()
    return view(db)
