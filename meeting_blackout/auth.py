"""Microsoft 365 sign-in via MSAL with a persistent token cache."""

from __future__ import annotations

import logging
import os

import msal

from .config import CONFIG_DIR, TOKEN_CACHE_FILE, Config

log = logging.getLogger(__name__)

SCOPES = ["Calendars.Read"]


class AuthError(RuntimeError):
    pass


class Auth:
    def __init__(self, cfg: Config):
        if not cfg.client_id:
            raise AuthError(
                "No client_id configured. Edit ~/.config/meeting-blackout/config.toml "
                "(see README.md, 'Register the app')."
            )
        self.cache = msal.SerializableTokenCache()
        if TOKEN_CACHE_FILE.exists():
            self.cache.deserialize(TOKEN_CACHE_FILE.read_text())
        self.app = msal.PublicClientApplication(
            cfg.client_id,
            authority=f"https://login.microsoftonline.com/{cfg.tenant}",
            token_cache=self.cache,
        )

    def _save(self) -> None:
        if not self.cache.has_state_changed:
            return
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        fd = os.open(TOKEN_CACHE_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(self.cache.serialize())
        os.chmod(TOKEN_CACHE_FILE, 0o600)

    def has_account(self) -> bool:
        return bool(self.app.get_accounts())

    def token_silent(self) -> str:
        """Return an access token without user interaction or raise AuthError."""
        accounts = self.app.get_accounts()
        if not accounts:
            raise AuthError("Not signed in. Run: meeting-blackout login")
        result = self.app.acquire_token_silent(SCOPES, account=accounts[0])
        self._save()
        if not result or "access_token" not in result:
            err = (result or {}).get("error_description", "token refresh failed")
            raise AuthError(f"Sign-in expired ({err}). Run: meeting-blackout login")
        return result["access_token"]

    def login(self, device_code: bool = False) -> str:
        """Interactive sign-in. Returns the signed-in username."""
        if device_code:
            flow = self.app.initiate_device_flow(scopes=SCOPES)
            if "user_code" not in flow:
                raise AuthError(f"Device flow failed: {flow.get('error_description')}")
            print(flow["message"], flush=True)
            result = self.app.acquire_token_by_device_flow(flow)
        else:
            print("Opening your browser to sign in to Microsoft 365...", flush=True)
            result = self.app.acquire_token_interactive(SCOPES, prompt="select_account")
        self._save()
        if "access_token" not in result:
            raise AuthError(f"Sign-in failed: {result.get('error_description', result)}")
        claims = result.get("id_token_claims") or {}
        return claims.get("preferred_username") or claims.get("name") or "unknown user"

    def logout(self) -> None:
        for acc in self.app.get_accounts():
            self.app.remove_account(acc)
        self._save()
        if TOKEN_CACHE_FILE.exists():
            TOKEN_CACHE_FILE.unlink()
