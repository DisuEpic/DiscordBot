import time
import aiohttp
from typing import Optional, List, Dict, Any, Tuple
from urllib.parse import quote
from config import API_BASE_URL, API_KEY, log


class BackendClient:
    CACHE_TTL = 120
    MAX_CACHE_ENTRIES = 3000

    def __init__(self, base_url: str, api_key: str = ""):
        self.base_url = str(base_url).rstrip("/")
        self.api_key = api_key
        self._session: Optional[aiohttp.ClientSession] = None

        self._config_cache: Dict[str, Optional[Dict[str, Any]]] = {}
        self._config_cache_time: Dict[str, float] = {}
        self._roles_cache: Dict[str, List[Dict[str, Any]]] = {}
        self._roles_cache_time: Dict[str, float] = {}

    async def get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            headers = {"X-Api-Key": self.api_key} if self.api_key else {}
            connector = aiohttp.TCPConnector(limit=100, ttl_dns_cache=300)
            self._session = aiohttp.ClientSession(
                connector=connector,
                timeout=aiohttp.ClientTimeout(total=4),
                headers=headers,
            )
        return self._session

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()

    def _prune_cache(self, data_dict: Dict[str, Any], time_dict: Dict[str, float]):
        if len(data_dict) <= self.MAX_CACHE_ENTRIES:
            return

        now = time.time()
        expired = [
            key for key, timestamp in time_dict.items()
            if now - timestamp >= self.CACHE_TTL
        ]
        for key in expired:
            data_dict.pop(key, None)
            time_dict.pop(key, None)

        if len(data_dict) > self.MAX_CACHE_ENTRIES:
            oldest = sorted(
                time_dict.items(), key=lambda item: item[1]
            )[: len(data_dict) // 5]
            for key, _ in oldest:
                data_dict.pop(key, None)
                time_dict.pop(key, None)

    async def _request(self, method: str, path: str, **kwargs) -> Tuple[Optional[int], Any]:
        url = f"{self.base_url}{path}"

        try:
            session = await self.get_session()
            async with session.request(method, url, **kwargs) as response:
                data = None
                if "json" in (response.content_type or ""):
                    data = await response.json()
                if response.status >= 400 and response.status != 404:
                    log.warning("API %s %s -> %s %s", method, path, response.status, data)
                return response.status, data
        except Exception:
            log.exception("API %s %s: запрос не удался", method, path)
            return None, None

    async def health(self) -> bool:
        status, _ = await self._request("GET", "/health")
        return status == 200

    async def verify_user(self, guild_id: str, discord_id: str) -> bool:
        status, _ = await self._request(
            "POST", "/users/verify", json={"guildId": guild_id, "discordId": discord_id}
        )
        return status == 200

    async def unverify_user(self, guild_id: str, discord_id: str) -> bool:
        status, _ = await self._request(
            "POST", "/users/unverify", json={"guildId": guild_id, "discordId": discord_id}
        )
        return status in (200, 404)

    async def update_user_role(
        self, guild_id: str, discord_id: str, role_id: str, add: bool
    ) -> bool:
        status, _ = await self._request(
            "POST",
            f"/users/{guild_id}/{discord_id}/roles",
            json={"roleId": role_id, "add": add},
        )
        return status == 200

    async def update_user_roles_batch(
        self,
        guild_id: str,
        discord_id: str,
        add_role_ids: List[str],
        remove_role_ids: List[str],
    ) -> bool:
        payload = {"addRoleIds": add_role_ids, "removeRoleIds": remove_role_ids}
        status, _ = await self._request(
            "POST", f"/users/{guild_id}/{discord_id}/roles/batch", json=payload
        )
        return status == 200

    async def get_user_profile(
        self, guild_id: str, discord_id: str
    ) -> Optional[Dict[str, Any]]:
        status, data = await self._request("GET", f"/users/{guild_id}/{discord_id}")
        return data if status == 200 else None

    def _update_cache(self, guild_id: str, data: Any):
        self._prune_cache(self._config_cache, self._config_cache_time)
        if isinstance(data, dict):
            self._config_cache[guild_id] = data
            self._config_cache_time[guild_id] = time.time()
        else:
            self._config_cache.pop(guild_id, None)
            self._config_cache_time.pop(guild_id, None)

    async def get_guild_config(self, guild_id: str) -> Optional[Dict[str, Any]]:
        now = time.time()
        cache_age = now - self._config_cache_time.get(guild_id, 0)
        if guild_id in self._config_cache and cache_age < self.CACHE_TTL:
            return self._config_cache[guild_id]

        status, data = await self._request("GET", f"/config/{guild_id}")
        if status == 200 and isinstance(data, dict):
            self._prune_cache(self._config_cache, self._config_cache_time)
            self._config_cache[guild_id] = data
            self._config_cache_time[guild_id] = now
            return data

        if status == 404:
            self._prune_cache(self._config_cache, self._config_cache_time)
            self._config_cache[guild_id] = None
            self._config_cache_time[guild_id] = now
            return None

        return self._config_cache.get(guild_id)

    async def get_guild_config_for_update(self, guild_id: str) -> dict | None:
        status, data = await self._request("GET", f"/config/{guild_id}")
        if status == 404:
            return {}
        if status == 200 and isinstance(data, dict):
            self._update_cache(guild_id, data)
            return data
        return None

    async def update_general_config(self, guild_id: str, log_channel_id: Optional[str]) -> bool:
        status, data = await self._request(
            "PUT", f"/config/{guild_id}/general", json={"logChannelId": log_channel_id}
        )
        if status == 200:
            self._update_cache(guild_id, data)
            return True
        return False

    async def update_security_config(self, guild_id: str, payload: Dict[str, Any]) -> bool:
        status, data = await self._request("PUT", f"/config/{guild_id}/security", json=payload)
        if status == 200:
            self._update_cache(guild_id, data)
            return True
        return False

    async def update_automod_filter(
        self,
        guild_id: str,
        rule_filter: str,
        enabled: bool,
        scope: dict | None = None,
    ) -> dict | None:
        payload = {"enabled": enabled}
        if scope is not None:
            payload["scope"] = scope

        status, data = await self._request(
            "PUT", f"/config/{guild_id}/security/automod/{rule_filter}", json=payload
        )
        if status != 200 or not isinstance(data, dict):
            return None

        self._update_cache(guild_id, data)
        return data

    async def update_welcome_config(self, guild_id: str, payload: Dict[str, Any]) -> bool:
        status, data = await self._request("PUT", f"/config/{guild_id}/welcome", json=payload)
        if status == 200:
            self._update_cache(guild_id, data)
            return True
        return False

    async def update_voice_config(self, guild_id: str, payload: Dict[str, Any]) -> bool:
        status, data = await self._request("PUT", f"/config/{guild_id}/voice", json=payload)
        if status == 200:
            self._update_cache(guild_id, data)
            return True
        return False

    async def update_ai_config(self, guild_id: str, payload: Dict[str, Any]) -> bool:
        status, data = await self._request("PUT", f"/config/{guild_id}/ai", json=payload)
        if status == 200:
            self._update_cache(guild_id, data)
            return True
        return False

    async def update_stats_config(self, guild_id: str, payload: Dict[str, Any]) -> bool:
        status, data = await self._request("PUT", f"/config/{guild_id}/stats", json=payload)
        if status == 200:
            self._update_cache(guild_id, data)
            return True
        return False

    async def update_levels_config(self, guild_id: str, payload: Dict[str, Any]) -> bool:
        status, data = await self._request("PUT", f"/config/{guild_id}/levels", json=payload)
        if status == 200:
            self._update_cache(guild_id, data)
            return True
        return False

    async def reset_guild_config(self, guild_id: str) -> bool:
        status, data = await self._request("POST", f"/config/{guild_id}/reset")
        if status == 200:
            self._update_cache(guild_id, data)
            return True
        return False

    # --- СИСТЕМА ОПЫТА И УРОВНЕЙ ---

    async def add_xp_batch(
        self, guild_id: str, entries: List[Dict[str, Any]]
    ) -> Optional[List[Dict[str, Any]]]:
        status, data = await self._request("POST", f"/levels/{guild_id}/batch", json=entries)
        if status == 200 and isinstance(data, list):
            return data
        return None

    async def get_level_profile(
        self, guild_id: str, discord_id: str
    ) -> Optional[Dict[str, Any]]:
        status, data = await self._request("GET", f"/levels/{guild_id}/{discord_id}")
        return data if status == 200 and isinstance(data, dict) else None

    async def get_level_leaderboard(
        self, guild_id: str, page: int = 1, limit: int = 10, sort: str = "xp"
    ) -> Optional[Dict[str, Any]]:
        status, data = await self._request(
            "GET", f"/levels/{guild_id}/top?page={page}&limit={limit}&sort={sort}"
        )
        return data if status == 200 and isinstance(data, dict) else None

    async def set_user_xp(
        self, guild_id: str, discord_id: str, total_xp: int, level: int
    ) -> bool:
        payload = {"totalXp": total_xp, "level": level}
        status, _ = await self._request(
            "PUT", f"/levels/{guild_id}/{discord_id}", json=payload
        )
        return status == 200

    async def import_levels_batch(
        self, guild_id: str, mode: str, items: List[Dict[str, Any]]
    ) -> Optional[int]:
        payload = {"mode": mode, "items": items}
        status, data = await self._request("POST", f"/levels/{guild_id}/import", json=payload)
        if status == 200 and isinstance(data, dict):
            return int(data.get("imported", len(items)))
        return None

    # --- РОЛИ ПО КНОПКАМ ---

    async def get_roles(self, guild_id: str, *, fresh: bool = False) -> List[Dict[str, Any]]:
        now = time.time()
        cache_age = now - self._roles_cache_time.get(guild_id, 0)
        if not fresh and guild_id in self._roles_cache and cache_age < self.CACHE_TTL:
            return self._roles_cache[guild_id]

        status, data = await self._request("GET", f"/roles?guildId={guild_id}")
        if status == 200 and isinstance(data, list):
            self._prune_cache(self._roles_cache, self._roles_cache_time)
            self._roles_cache[guild_id] = data
            self._roles_cache_time[guild_id] = now
            return data

        return [] if fresh else self._roles_cache.get(guild_id, [])

    async def add_role(self, guild_id: str, category: str, emoji: str, role_id: str, name: str) -> bool:
        payload = {
            "guildId": guild_id,
            "category": category,
            "emoji": emoji,
            "roleId": role_id,
            "name": name,
        }
        status, _ = await self._request("POST", "/roles", json=payload)
        if status == 200:
            self._roles_cache.pop(guild_id, None)
            self._roles_cache_time.pop(guild_id, None)
            return True
        return False

    async def delete_role(self, guild_id: str, role_id: str) -> bool:
        status, _ = await self._request("DELETE", f"/roles/{guild_id}/{role_id}")
        if status == 200:
            self._roles_cache.pop(guild_id, None)
            self._roles_cache_time.pop(guild_id, None)
            return True
        return False

    async def delete_category_roles(self, guild_id: str, category: str) -> bool:
        status, _ = await self._request(
            "DELETE", f"/roles/category/{guild_id}/{quote(category, safe='')}"
        )
        if status == 200:
            self._roles_cache.pop(guild_id, None)
            self._roles_cache_time.pop(guild_id, None)
            return True
        return False
    
    # --- СИСТЕМА ТИКЕТОВ ---
    async def update_tickets_config(self, guild_id: str, payload: Dict[str, Any]) -> bool:
        status, data = await self._request("PUT", f"/config/{guild_id}/tickets", json=payload)
        if status == 200:
            self._update_cache(guild_id, data)
            return True
        return False

    async def reserve_ticket(self, guild_id: str, author_id: str) -> Tuple[Optional[int], Any]:
        return await self._request(
            "POST", f"/tickets/{guild_id}/reserve", json={"authorId": author_id}
        )

    async def create_ticket(
        self,
        guild_id: str,
        ticket_number: int,
        author_id: str,
        channel_id: str,
        topic: str,
        subject: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        payload = {
            "ticketNumber": ticket_number,
            "authorId": author_id,
            "channelId": channel_id,
            "topic": topic,
            "subject": subject,
        }
        status, data = await self._request("POST", f"/tickets/{guild_id}", json=payload)
        return data if status == 200 and isinstance(data, dict) else None

    async def get_ticket_by_channel(self, channel_id: str) -> Optional[Dict[str, Any]]:
        status, data = await self._request("GET", f"/tickets/by-channel/{channel_id}")
        return data if status == 200 and isinstance(data, dict) else None

    async def claim_ticket(self, channel_id: str, staff_id: str) -> Tuple[Optional[int], Any]:
        return await self._request(
            "POST", f"/tickets/by-channel/{channel_id}/claim", json={"staffId": staff_id}
        )

    async def close_ticket(
        self, channel_id: str, closed_by_id: str, resolution_note: Optional[str] = None
    ) -> Tuple[Optional[int], Any]:
        payload = {"closedById": closed_by_id, "resolutionNote": resolution_note}
        return await self._request(
            "POST", f"/tickets/by-channel/{channel_id}/close", json=payload
        )


api = BackendClient(API_BASE_URL, API_KEY)