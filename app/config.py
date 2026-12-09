from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    secret_key: str
    paystack_secret_key: str = ""
    monnify_api_key: str
    monnify_secret_key: str
    monnify_contract_code: str
    dojah_app_id: str = ""
    dojah_secret_key: str = ""


settings = Settings()
