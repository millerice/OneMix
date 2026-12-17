"""settings 表读写。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import Setting

KEY_DASHSCOPE_API = "dashscope_api_key"
KEY_ARK_API = "ark_api_key"
KEY_GPT_IMAGE_API = "gpt_image_api_key"


def get_setting_record(db: Session, key: str) -> Setting | None:
    return db.get(Setting, key)


def get_setting(db: Session, key: str) -> str | None:
    row = get_setting_record(db, key)
    if not row or not row.value:
        return None
    s = row.value.strip()
    return s or None


def set_setting(db: Session, key: str, value: str) -> None:
    cleaned = value.strip()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    row = db.get(Setting, key)
    if row:
        row.value = cleaned
        row.updated_at = now
    else:
        db.add(Setting(key=key, value=cleaned, updated_at=now))
    db.commit()


def delete_setting(db: Session, key: str) -> None:
    row = db.get(Setting, key)
    if row:
        db.delete(row)
        db.commit()


def get_dashscope_record(db: Session) -> Setting | None:
    return get_setting_record(db, KEY_DASHSCOPE_API)


def get_dashscope_api_key(db: Session) -> str | None:
    return get_setting(db, KEY_DASHSCOPE_API)


def set_dashscope_api_key(db: Session, api_key: str) -> None:
    set_setting(db, KEY_DASHSCOPE_API, api_key)


def delete_dashscope_api_key(db: Session) -> None:
    delete_setting(db, KEY_DASHSCOPE_API)


def get_ark_record(db: Session) -> Setting | None:
    return get_setting_record(db, KEY_ARK_API)


def get_ark_api_key(db: Session) -> str | None:
    return get_setting(db, KEY_ARK_API)


def set_ark_api_key(db: Session, api_key: str) -> None:
    set_setting(db, KEY_ARK_API, api_key)


def delete_ark_api_key(db: Session) -> None:
    delete_setting(db, KEY_ARK_API)


def get_gpt_image_record(db: Session) -> Setting | None:
    return get_setting_record(db, KEY_GPT_IMAGE_API)


def get_gpt_image_api_key(db: Session) -> str | None:
    return get_setting(db, KEY_GPT_IMAGE_API)


def set_gpt_image_api_key(db: Session, api_key: str) -> None:
    set_setting(db, KEY_GPT_IMAGE_API, api_key)


def delete_gpt_image_api_key(db: Session) -> None:
    delete_setting(db, KEY_GPT_IMAGE_API)
