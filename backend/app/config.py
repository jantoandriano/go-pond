from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    db_host: str = "localhost"
    db_port: int = 5432
    db_user: str = "gopond"
    db_password: str
    db_name: str = "gopond"
    device_key: str
    telegram_bot_token: str = ""
    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    time_zone: str = "Asia/Jakarta"


settings = Settings()
