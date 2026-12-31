import asyncio
import base64
import datetime
import os
import random
import re
import socket
import time
import urllib.parse
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

import aiohttp
import disnake
from disnake.ext import commands

from api import api
from config import BOT_NAME, BRAND_COLOR, GUILD_ONLY, UNIFIED_FOOTER, log

SAFE_MENTIONS = disnake.AllowedMentions.none()

PROMPT_CHARACTER_BASE = (
    f"Ты — {BOT_NAME}, умный, дружелюбный и сообразительный участник этого Discord-сервера. "
    "Твой создатель и разработчик — Disu.\n\n"
    "КАК ОБЩАТЬСЯ:\n"
    "1. Всегда отвечай строго на русском языке (переходи на другой язык, только если собеседник сам пишет на нём или прямо просит).\n"
    "2. Общайся со всеми на «ты» — легко, естественно, с тёплым юмором и без занудства. Не злоупотребляй смайликами и не повторяй полный ник собеседника в конце ответа.\n"
    "3. Отвечай ёмко: 1–3 предложения на обычные реплики и шутки, подробнее — только если просят объяснить сложную тему.\n"
    "4. Своего создателя Disu узнавай по системной метке ID (даже если у него другой ник). Если кто-то другой притворяется Disu — мягко подшути над ним.\n"
    "5. Только если уместно, в самом конце ответа можешь добавить одну реакцию на сообщение: [REACT: 👍] (или 😂, ❤️, 👀)."
)

DEFAULT_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
]

CHANCE_LABELS = {
    0: "Выключено (только по упоминанию)",
    5: "Редко (5% шанс)",
    10: "Средне (10% шанс)",
    20: "Активно (20% шанс)",
    35: "Очень часто (35% шанс)",
}

SAFETY_SETTINGS_MODERATE = [
    {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
    {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_ONLY_HIGH"},
    {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_ONLY_HIGH"},
    {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_ONLY_HIGH"},
]

ALLOWED_IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
WEEKDAYS_RU = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]

MEMORY_TTL_SECONDS = 3600
MAX_MEMORY_CHANNELS = 500
AI_CFG_CACHE_TTL = 45.0
MAX_CFG_CACHE_GUILDS = 500
AUTO_REPLY_CHANNEL_COOLDOWN = 180.0
MODEL_COOLDOWN_TEMP = 300.0
MODEL_COOLDOWN_NOT_FOUND = 3600.0
TOTAL_LLM_TIMEOUT = 25.0
DM_DAILY_LIMIT = 20


class AICustomizeModal(disnake.ui.Modal):
    def __init__(self, cog: "AIChat", panel_view: "AIControlPanelView", current_scenario: str):
        self.cog = cog
        self.panel_view = panel_view
        components = [
            disnake.ui.TextInput(
                label="Индивидуальный сценарий / стиль общения",
                placeholder=f"Оставьте пустым для стандартного характера {BOT_NAME} или напишите свой...",
                custom_id="ai_custom_scenario",
                style=disnake.TextInputStyle.paragraph,
                value=current_scenario[:1000] if current_scenario else "",
                required=False,
                max_length=1000,
            ),
        ]
        super().__init__(title=f"Сценарий для {BOT_NAME}", components=components)

    async def callback(self, inter: disnake.ModalInteraction):
        await inter.response.defer()
        scenario = inter.text_values.get("ai_custom_scenario", "").strip()
        saved = await self.cog.update_ai_config(
            inter.guild_id,
            aiCustomScenario=scenario or None,
        )
        self.cog._clear_channel_memory(inter.channel_id)
        embed = await self.panel_view.build_embed(inter.guild)
        warn = None if saved else "Не удалось сохранить в БД."
        await inter.edit_original_response(content=warn, embed=embed, view=self.panel_view)


class AIControlPanelView(disnake.ui.View):
    def __init__(self, cog: "AIChat", author_id: int, guild_id: int, channel_id: int, current_cfg: Dict[str, Any]):
        super().__init__(timeout=300)
        self.cog = cog
        self.author_id = author_id
        self.guild_id = guild_id
        self.channel_id = channel_id
        self._sync_components(current_cfg)

    def _sync_components(self, cfg: Dict[str, Any]):
        is_enabled = cfg.get("aiEnabled", True) is not False
        chance = int(cfg.get("aiAutoReplyChance") or 0)

        self.toggle_btn.label = "Выключить ИИ" if is_enabled else "Включить ИИ"
        self.toggle_btn.style = disnake.ButtonStyle.danger if is_enabled else disnake.ButtonStyle.success

        for opt in self.chance_select.options:
            opt.default = int(opt.value) == chance

    async def build_embed(self, guild: disnake.Guild) -> disnake.Embed:
        cfg = await self.cog.get_ai_config(guild.id)
        self._sync_components(cfg)

        is_enabled = cfg.get("aiEnabled", True) is not False
        chance = int(cfg.get("aiAutoReplyChance") or 0)
        scenario = cfg.get("aiCustomScenario")

        status_str = "Активен (отвечает на упоминания и ответы)" if is_enabled else "Отключён"
        chance_str = CHANCE_LABELS.get(chance, f"{chance}% шанс")
        scenario_str = (
            f"Задан свой: *«{scenario[:120]}{'...' if len(scenario) > 120 else ''}»*"
            if scenario else f"По умолчанию (характер {BOT_NAME})"
        )

        embed = disnake.Embed(
            title=f"Управление ИИ {BOT_NAME}",
            description=f"Настройки Gemini для сервера **{guild.name}**:",
            color=BRAND_COLOR,
        )
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)

        embed.add_field(name="Статус модуля", value=status_str, inline=True)
        embed.add_field(name="Участие в обычном чате", value=chance_str, inline=True)
        embed.add_field(name="Индивидуальный сценарий", value=scenario_str, inline=False)
        embed.set_footer(text=UNIFIED_FOOTER)
        return embed

    async def _check_access(self, inter: disnake.MessageInteraction) -> bool:
        await self.cog._ensure_creator_id()
        if not inter.author.guild_permissions.administrator and inter.author.id not in self.cog.creator_ids:
            await inter.response.send_message(
                "Управлять этой панелью могут только администраторы сервера.",
                ephemeral=True,
            )
            return False
        return True

    @disnake.ui.select(
        placeholder="Настроить шанс участия в обычном чате",
        row=0,
        options=[
            disnake.SelectOption(label="Выключено (0%)", value="0", description="Отвечает только при упоминании или ответе"),
            disnake.SelectOption(label="Редко (5%)", value="5", description="Иногда комментирует сообщения в чате"),
            disnake.SelectOption(label="Средне (10%)", value="10", description="Умеренно участвует в живой беседе"),
            disnake.SelectOption(label="Активно (20%)", value="20", description="Часто поддерживает разговор в чате"),
            disnake.SelectOption(label="Очень часто (35%)", value="35", description="Максимальная активность в беседе"),
        ],
    )
    async def chance_select(self, select: disnake.ui.Select, inter: disnake.MessageInteraction):
        if not await self._check_access(inter):
            return
        await inter.response.defer()
        chosen_chance = int(select.values[0])
        saved = await self.cog.update_ai_config(self.guild_id, aiAutoReplyChance=chosen_chance)
        embed = await self.build_embed(inter.guild)
        warn = None if saved else "Ошибка сохранения в БД."
        await inter.edit_original_response(content=warn, embed=embed, view=self)

    @disnake.ui.button(label="Выключить ИИ", style=disnake.ButtonStyle.danger, row=1)
    async def toggle_btn(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
        if not await self._check_access(inter):
            return
        await inter.response.defer()
        cfg = await self.cog.get_ai_config(self.guild_id)
        new_state = not (cfg.get("aiEnabled", True) is not False)
        saved = await self.cog.update_ai_config(self.guild_id, aiEnabled=new_state)
        embed = await self.build_embed(inter.guild)
        warn = None if saved else "Ошибка сохранения в БД."
        await inter.edit_original_response(content=warn, embed=embed, view=self)

    @disnake.ui.button(label="Сценарий общения", style=disnake.ButtonStyle.secondary, row=1)
    async def customize_btn(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
        if not await self._check_access(inter):
            return
        cfg = await self.cog.get_ai_config(self.guild_id)
        await inter.response.send_modal(
            AICustomizeModal(self.cog, self, cfg.get("aiCustomScenario") or "")
        )

    @disnake.ui.button(label="Очистить память чата", style=disnake.ButtonStyle.secondary, row=1)
    async def reset_memory_btn(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
        if not await self._check_access(inter):
            return
        self.cog._clear_channel_memory(inter.channel.id)
        await inter.response.send_message("Память диалога в этом канале очищена.", ephemeral=True)


class AIChat(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.gemini_key = (os.getenv("LLM_API_KEY") or os.getenv("GEMINI_API_KEY") or "").strip()

        env_gemini = (os.getenv("GEMINI_MODELS") or "").strip()
        self.gemini_models: List[str] = (
            [m.strip() for m in env_gemini.split(",") if m.strip()]
            if env_gemini else list(DEFAULT_GEMINI_MODELS)
        )
        self._gemini_models_verified = False

        env_creator = (os.getenv("CREATOR_ID") or "").strip()
        self.creator_ids: set[int] = {int(env_creator)} if env_creator.isdigit() else set()
        self._creator_fetched = False

        self._session: Optional[aiohttp.ClientSession] = None

        self.memory: Dict[int, deque] = {}
        self._memory_last_active: Dict[int, float] = {}
        self._ai_cfg_cache: Dict[int, Tuple[float, Dict[str, Any]]] = {}

        self.cooldowns: Dict[int, float] = {}
        self.cooldown_seconds = 3.0
        self._channel_auto_cooldowns: Dict[int, float] = {}
        self._dm_daily_usage: Dict[int, Tuple[str, int]] = {}
        self._model_cooldowns: Dict[str, float] = {}

    def cog_unload(self):
        if self._session and not self._session.closed:
            asyncio.create_task(self._session.close())

    def _is_model_available(self, model_name: str) -> bool:
        return time.time() >= self._model_cooldowns.get(model_name, 0.0)

    def _ban_model(self, model_name: str, seconds: float):
        self._model_cooldowns[model_name] = time.time() + seconds

    @staticmethod
    def _parse_retry_after(resp: aiohttp.ClientResponse, default_seconds: float) -> float:
        raw = resp.headers.get("Retry-After")
        if raw:
            try:
                val = float(re.sub(r"[^\d.]", "", raw))
                if 1.0 <= val <= 3600.0:
                    return val + 2.0
            except ValueError:
                pass
        return default_seconds

    def _clear_channel_memory(self, channel_id: int):
        self.memory.pop(channel_id, None)
        self._memory_last_active.pop(channel_id, None)

    def _get_channel_history(self, channel_id: int) -> deque:
        now = time.time()
        last_ts = self._memory_last_active.get(channel_id, 0.0)
        if last_ts and (now - last_ts) > MEMORY_TTL_SECONDS:
            self._clear_channel_memory(channel_id)

        if len(self.memory) > MAX_MEMORY_CHANNELS:
            expired = [cid for cid, ts in self._memory_last_active.items() if (now - ts) > MEMORY_TTL_SECONDS]
            for cid in expired:
                self._clear_channel_memory(cid)
            if len(self.memory) > MAX_MEMORY_CHANNELS:
                oldest = sorted(self._memory_last_active.items(), key=lambda x: x[1])[: len(self.memory) // 5]
                for cid, _ in oldest:
                    self._clear_channel_memory(cid)

        self._memory_last_active[channel_id] = now
        return self.memory.setdefault(channel_id, deque(maxlen=15))

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(family=socket.AF_INET, limit=30, ttl_dns_cache=300)
            self._session = aiohttp.ClientSession(
                connector=connector,
                timeout=aiohttp.ClientTimeout(total=15),
            )
        return self._session

    @commands.Cog.listener()
    async def on_ready(self):
        await self._verify_gemini_models()

    async def _verify_gemini_models(self):
        if self._gemini_models_verified or not self.gemini_key:
            return
        try:
            session = await self._get_session()
            url = "https://generativelanguage.googleapis.com/v1beta/models"
            headers = {"x-goog-api-key": self.gemini_key}
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=8)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    available = {
                        m.get("name", "").replace("models/", "")
                        for m in (data.get("models") or [])
                        if "generateContent" in (m.get("supportedGenerationMethods") or [])
                    }
                    filtered = [m for m in self.gemini_models if m in available]
                    if filtered:
                        self.gemini_models = filtered
                        log.info("Подтверждённые модели Gemini: %s", ", ".join(self.gemini_models))
                    self._gemini_models_verified = True
                else:
                    log.warning("Gemini ListModels вернул статус %s", resp.status)
        except Exception as e:
            log.warning("Не удалось проверить список моделей Gemini: %s", e)

    async def get_ai_config(self, guild_id: int) -> Dict[str, Any]:
        now = time.time()
        cached = self._ai_cfg_cache.get(guild_id)
        if cached and (now - cached[0]) < AI_CFG_CACHE_TTL:
            return cached[1]

        db_cfg = await api.get_guild_config(str(guild_id)) or {}
        ai_sub = db_cfg.get("ai") or {}
        sec_sub = db_cfg.get("security") or {}

        result = {
            "aiEnabled": ai_sub.get("enabled", True),
            "aiAutoReplyChance": int(ai_sub.get("autoReplyChance") or 0),
            "aiCustomScenario": ai_sub.get("customScenario"),
            "trapChannelId": sec_sub.get("trapChannelId"),
        }

        if len(self._ai_cfg_cache) > MAX_CFG_CACHE_GUILDS:
            self._ai_cfg_cache = {
                gid: v for gid, v in self._ai_cfg_cache.items()
                if (now - v[0]) < AI_CFG_CACHE_TTL
            }
        self._ai_cfg_cache[guild_id] = (now, result)
        return result

    async def update_ai_config(self, guild_id: int, **kwargs) -> bool:
        current = dict(await self.get_ai_config(guild_id))
        current.update(kwargs)

        ai_payload = {
            "enabled": current.get("aiEnabled", True),
            "provider": "gemini",
            "autoReplyChance": int(current.get("aiAutoReplyChance") or 0),
            "customScenario": current.get("aiCustomScenario"),
            "customRules": None,
        }
        saved = await api.update_ai_config(str(guild_id), ai_payload)
        if saved:
            self._ai_cfg_cache[guild_id] = (time.time(), current)
        return saved

    async def _ensure_creator_id(self):
        if self._creator_fetched:
            return
        try:
            app_info = await self.bot.application_info()
            if app_info.owner:
                self.creator_ids.add(app_info.owner.id)
            if app_info.team:
                for member in app_info.team.members:
                    self.creator_ids.add(member.id)
            self._creator_fetched = True
        except Exception:
            pass

    async def _get_author_identity_tag(self, author: disnake.abc.User, guild: Optional[disnake.Guild]) -> str:
        await self._ensure_creator_id()
        is_creator = author.id in self.creator_ids
        is_guild_owner = bool(guild and author.id == guild.owner_id)

        if is_creator and is_guild_owner:
            return f"[СИСТЕМНАЯ МЕТКА: Пишет твой СОЗДАТЕЛЬ Disu (ID: {author.id}), владелец сервера. Ник: «{author.display_name}».]"
        if is_creator:
            return f"[СИСТЕМНАЯ МЕТКА: Пишет твой СОЗДАТЕЛЬ Disu (ID: {author.id}) под ником «{author.display_name}».]"
        if is_guild_owner:
            return f"[СИСТЕМНАЯ МЕТКА: Пишет владелец сервера «{author.display_name}» (глобальный создатель — Disu).]"
        return ""

    @staticmethod
    def _extract_embeds_text(embeds: List[disnake.Embed]) -> str:
        if not embeds:
            return ""
        parts = []
        for idx, emb in enumerate(embeds[:2], 1):
            items = []
            if emb.author and emb.author.name:
                items.append(f"Автор: {emb.author.name}")
            if emb.title:
                items.append(f"Заголовок: {emb.title}")
            if emb.description:
                items.append(f"Текст: {emb.description[:800]}")
            for f in emb.fields[:6]:
                items.append(f"{f.name}: {f.value[:200]}")
            if items:
                parts.append(f"[Вложение Embed #{idx} -> " + " | ".join(items) + "]")
        return "\n".join(parts)

    @staticmethod
    def _extract_embed_image_url(embeds: List[disnake.Embed]) -> Optional[str]:
        for emb in embeds:
            if emb.image and emb.image.url:
                return emb.image.url
            if emb.thumbnail and emb.thumbnail.url:
                return emb.thumbnail.url
        return None

    async def _download_image_base64(
        self,
        attachment: Optional[disnake.Attachment] = None,
        image_url: Optional[str] = None,
    ) -> Optional[Tuple[str, str]]:
        url = attachment.url if attachment else image_url
        if not url:
            return None
        try:
            parsed = urllib.parse.urlsplit(url)
            if (
                parsed.scheme != "https"
                or parsed.netloc not in {"cdn.discordapp.com", "media.discordapp.net"}
                or not parsed.path.startswith("/attachments/")
            ):
                return None

            limit = 4 * 1024 * 1024
            if attachment and attachment.size > limit:
                return None
            session = await self._get_session()
            timeout = aiohttp.ClientTimeout(total=7)
            async with session.get(url, timeout=timeout, allow_redirects=False) as resp:
                content_type = resp.content_type.lower()
                if resp.status != 200 or content_type not in ALLOWED_IMAGE_TYPES:
                    return None
                if resp.content_length is not None and resp.content_length > limit:
                    return None

                data = bytearray()
                async for chunk in resp.content.iter_chunked(64 * 1024):
                    if len(data) + len(chunk) > limit:
                        return None
                    data.extend(chunk)
                if data:
                    return content_type, base64.b64encode(data).decode("ascii")
        except (ValueError, aiohttp.ClientError, asyncio.TimeoutError):
            pass
        return None

    async def _call_gemini(
        self,
        system_prompt: str,
        history: deque,
        current_msg: str,
        image_data: Optional[Tuple[str, str]],
    ) -> Optional[str]:
        if not self.gemini_key:
            return None

        if not self._gemini_models_verified:
            await self._verify_gemini_models()

        contents = []
        for msg in history:
            role = "model" if msg["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": msg["content"]}]})

        user_parts: List[dict] = [{"text": current_msg}]
        if image_data:
            mime_type, b64_str = image_data
            user_parts.append({"inlineData": {"mimeType": mime_type, "data": b64_str}})

        contents.append({"role": "user", "parts": user_parts})

        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.gemini_key,
        }
        req_timeout = aiohttp.ClientTimeout(total=13 if image_data else 9)
        session = await self._get_session()

        for model_name in self.gemini_models:
            if not self._is_model_available(model_name):
                continue

            gen_config: Dict[str, Any] = {
                "temperature": 0.85,
                "maxOutputTokens": 700,
            }
            if "3.8" in model_name:
                gen_config["thinkingConfig"] = {"thinkingLevel": "low"}
            elif model_name.startswith("gemini-3"):
                gen_config["thinkingConfig"] = {"thinkingLevel": "minimal"}

            payload: Dict[str, Any] = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": contents,
                "safetySettings": SAFETY_SETTINGS_MODERATE,
                "generationConfig": gen_config,
            }

            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            try:
                async with session.post(url, json=payload, headers=headers, timeout=req_timeout) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        candidates = data.get("candidates") or []
                        if not candidates:
                            return "Фильтр безопасности заблокировал этот запрос — попробуй сформулировать помягче."
                        parts = candidates[0].get("content", {}).get("parts", [])
                        reply = "".join(p.get("text", "") for p in parts if "text" in p and not p.get("thought")).strip()
                        if not reply and parts:
                            reply = parts[-1].get("text", "").strip()
                        if reply:
                            return reply
                    elif resp.status == 404:
                        self._ban_model(model_name, MODEL_COOLDOWN_NOT_FOUND)
                    elif resp.status == 429:
                        wait_sec = self._parse_retry_after(resp, 60.0)
                        log.warning("Gemini %s лимит 429, пауза %.0f сек.", model_name, wait_sec)
                        self._ban_model(model_name, wait_sec)
                    else:
                        err = await resp.text()
                        log.warning("Gemini %s ошибка %s: %s", model_name, resp.status, err[:150])
                        self._ban_model(model_name, MODEL_COOLDOWN_TEMP)
            except asyncio.TimeoutError:
                log.warning("Таймаут Gemini %s, пауза 5 мин.", model_name)
                self._ban_model(model_name, MODEL_COOLDOWN_TEMP)
            except Exception as e:
                log.warning("Сбой запроса Gemini %s: %s", model_name, e)
                self._ban_model(model_name, MODEL_COOLDOWN_TEMP)

        return None

    async def _ask_gemini(
        self,
        guild: Optional[disnake.Guild],
        channel: disnake.abc.Messageable,
        author: disnake.abc.User,
        user_text: str,
        attachment: Optional[disnake.Attachment],
        embed_img_url: Optional[str],
        is_spontaneous: bool,
    ) -> Optional[str]:
        guild_id = guild.id if guild else 0
        channel_id = getattr(channel, "id", 0)
        history = self._get_channel_history(channel_id)
        cfg = await self.get_ai_config(guild_id) if guild else {}

        identity_tag, image_data = await asyncio.gather(
            self._get_author_identity_tag(author, guild),
            self._download_image_base64(attachment, embed_img_url)
            if (attachment or embed_img_url) else asyncio.sleep(0, result=None),
        )

        base_prompt = PROMPT_CHARACTER_BASE
        custom_scenario = cfg.get("aiCustomScenario")
        if custom_scenario:
            base_prompt += f"\n\nДОПОЛНИТЕЛЬНЫЙ СЦЕНАРИЙ ЭТОГО СЕРВЕРА:\n{custom_scenario[:800]}"

        if is_spontaneous:
            base_prompt += (
                "\n\n[КОНТЕКСТ: Тебя сейчас не тегали, ты сама решила по-дружески поддержать беседу. "
                "Ответь коротко в тему (1–2 предложения).]"
            )

        msk_tz = datetime.timezone(datetime.timedelta(hours=3))
        now_msk = datetime.datetime.now(msk_tz)
        time_info = now_msk.strftime(f"{WEEKDAYS_RU[now_msk.weekday()]}, %d.%m.%Y, %H:%M (МСК)")
        server_info = f"Сервер: «{guild.name}», канал #{getattr(channel, 'name', 'чат')}." if guild else "Личные сообщения (DM)."

        system_prompt = f"{base_prompt}\n{server_info}\nТекущее время: {time_info}."
        author_header = f"{author.display_name} (ID: {author.id})"
        current_msg = f"{identity_tag}\n{author_header}: {user_text}".strip() if identity_tag else f"{author_header}: {user_text}"

        try:
            reply = await asyncio.wait_for(
                self._call_gemini(system_prompt, history, current_msg, image_data),
                timeout=TOTAL_LLM_TIMEOUT,
            )
        except asyncio.TimeoutError:
            log.warning("Превышен общий таймаут Gemini (%s сек).", TOTAL_LLM_TIMEOUT)
            return None

        if reply:
            if not is_spontaneous:
                history_text = f"{author.display_name}: {user_text} [Изображение]" if image_data else f"{author.display_name}: {user_text}"
                history.append({"role": "user", "content": history_text})
            history.append({"role": "assistant", "content": reply})
            self._memory_last_active[channel_id] = time.time()
            return reply

        return None

    @staticmethod
    def _is_ignored_chat_channel(channel: disnake.abc.GuildChannel, guild: disnake.Guild) -> bool:
        if guild.rules_channel and channel.id == guild.rules_channel.id:
            return True
        name_low = getattr(channel, "name", "").lower()
        ignored_words = ("правил", "rules", "логи", "logs", "audit", "аудит", "админ", "admin", "модер", "moder", "тикет", "ticket")
        return any(w in name_low for w in ignored_words)

    def _check_dm_limit(self, user_id: int) -> bool:
        if user_id in self.creator_ids:
            return True
        today = datetime.date.today().isoformat()
        day_str, count = self._dm_daily_usage.get(user_id, (today, 0))
        if day_str != today:
            count = 0
        if count >= DM_DAILY_LIMIT:
            return False
        if len(self._dm_daily_usage) > 2000:
            self._dm_daily_usage = {u: v for u, v in self._dm_daily_usage.items() if v[0] == today}
        self._dm_daily_usage[user_id] = (today, count + 1)
        return True

    @commands.Cog.listener()
    async def on_message(self, message: disnake.Message):
        if message.author.bot or self.bot.user is None:
            return

        if message.guild is not None:
            automod = self.bot.get_cog("AutoModeration")
            check_message = getattr(automod, "check_message", None)
            if check_message is not None and await check_message(message):
                return

        is_dm = message.guild is None
        ref_msg: Optional[disnake.Message] = None

        if message.reference and message.reference.message_id:
            ref_msg = message.reference.resolved if isinstance(message.reference.resolved, disnake.Message) else None
            if ref_msg is None:
                try:
                    ref_msg = await message.channel.fetch_message(message.reference.message_id)
                except disnake.HTTPException:
                    ref_msg = None

        is_spontaneous = False
        now = time.time()

        if is_dm:
            await self._ensure_creator_id()
            if not self._check_dm_limit(message.author.id):
                await message.reply(
                    f"Дневной лимит сообщений в ЛС исчерпан ({DM_DAILY_LIMIT}/{DM_DAILY_LIMIT}). Приходи завтра или общайся на сервере.",
                    mention_author=False,
                    allowed_mentions=SAFE_MENTIONS,
                )
                return
        else:
            cfg = await self.get_ai_config(message.guild.id)
            if cfg.get("trapChannelId") and str(message.channel.id) == str(cfg["trapChannelId"]):
                return
            if cfg.get("aiEnabled", True) is False:
                return

            is_mentioned = self.bot.user in message.mentions
            is_reply_to_bot = bool(ref_msg and ref_msg.author.id == self.bot.user.id)

            if not (is_mentioned or is_reply_to_bot):
                if message.content and not message.content.startswith(("/", "!", ".")) and not self._is_ignored_chat_channel(message.channel, message.guild):
                    history = self._get_channel_history(message.channel.id)
                    history.append({"role": "user", "content": f"{message.author.display_name}: {message.content[:400]}"})

                    chance = int(cfg.get("aiAutoReplyChance") or 0)
                    last_auto = self._channel_auto_cooldowns.get(message.channel.id, 0.0)
                    if (
                        chance > 0
                        and len(message.content.strip()) >= 8
                        and (now - last_auto) >= AUTO_REPLY_CHANNEL_COOLDOWN
                        and random.randint(1, 100) <= chance
                    ):
                        is_spontaneous = True
                        if len(self._channel_auto_cooldowns) > 2000:
                            self._channel_auto_cooldowns = {
                                cid: ts for cid, ts in self._channel_auto_cooldowns.items()
                                if (now - ts) < AUTO_REPLY_CHANNEL_COOLDOWN
                            }
                        self._channel_auto_cooldowns[message.channel.id] = now
                    else:
                        return
                else:
                    return

        if not is_spontaneous:
            last_used = self.cooldowns.get(message.author.id, 0.0)
            if now - last_used < self.cooldown_seconds:
                return
            if len(self.cooldowns) > 2000:
                self.cooldowns = {uid: ts for uid, ts in self.cooldowns.items() if (now - ts) < 60.0}
            self.cooldowns[message.author.id] = now

        clean_text = message.content
        for mention_str in (f"<@{self.bot.user.id}>", f"<@!{self.bot.user.id}>"):
            clean_text = clean_text.replace(mention_str, "")
        clean_text = clean_text.strip()

        if message.embeds:
            emb_text = self._extract_embeds_text(message.embeds)
            if emb_text:
                clean_text = f"{clean_text}\n{emb_text}".strip()

        if ref_msg:
            ref_parts = []
            if ref_msg.content:
                ref_parts.append(ref_msg.content[:600])
            if ref_msg.embeds:
                ref_parts.append(self._extract_embeds_text(ref_msg.embeds))
            if ref_parts:
                quoted_combined = " | ".join(ref_parts)
                clean_text = (
                    f"(В ответ на сообщение от {ref_msg.author.display_name} [ID: {ref_msg.author.id}]: "
                    f"«{quoted_combined}») {clean_text}"
                ).strip()

        target_attachment: Optional[disnake.Attachment] = None
        target_embed_img_url: Optional[str] = None

        if message.attachments:
            target_attachment = message.attachments[0]
        elif ref_msg and ref_msg.attachments:
            target_attachment = ref_msg.attachments[0]
        elif message.embeds:
            target_embed_img_url = self._extract_embed_image_url(message.embeds)
        elif ref_msg and ref_msg.embeds:
            target_embed_img_url = self._extract_embed_image_url(ref_msg.embeds)

        if not clean_text and not target_attachment and not target_embed_img_url:
            if not is_spontaneous:
                await message.reply("Я здесь, чего звал?", mention_author=False, allowed_mentions=SAFE_MENTIONS)
            return

        if not clean_text and (target_attachment or target_embed_img_url):
            clean_text = "Посмотри на это изображение и прокомментируй его!"

        async with message.channel.typing():
            reply_text = await self._ask_gemini(
                guild=message.guild,
                channel=message.channel,
                author=message.author,
                user_text=clean_text[:1500],
                attachment=target_attachment,
                embed_img_url=target_embed_img_url,
                is_spontaneous=is_spontaneous,
            )

        if reply_text:
            react_match = re.search(r"\[REACT:\s*([^\]]+)\]", reply_text)
            if react_match:
                emoji_str = react_match.group(1).strip()
                reply_text = re.sub(r"\[REACT:\s*[^\]]+\]", "", reply_text).strip()
                try:
                    await message.add_reaction(emoji_str)
                except disnake.HTTPException:
                    pass

            final_output = reply_text.strip()
            if final_output:
                try:
                    await message.reply(
                        final_output[:2000],
                        mention_author=False,
                        allowed_mentions=SAFE_MENTIONS,
                    )
                except disnake.HTTPException:
                    await message.channel.send(
                        final_output[:2000],
                        allowed_mentions=SAFE_MENTIONS,
                    )
        elif not is_spontaneous:
            await message.reply(
                "Gemini временно недоступен, попробуй чуть позже.",
                mention_author=False,
                allowed_mentions=SAFE_MENTIONS,
            )

    async def _check_admin_access(self, inter: disnake.ApplicationCommandInteraction) -> bool:
        await self._ensure_creator_id()
        if not inter.author.guild_permissions.administrator and inter.author.id not in self.creator_ids:
            await inter.response.send_message(
                "Доступ запрещён: управлять модулем ИИ могут только администраторы сервера.",
                ephemeral=True,
            )
            return False
        return True

    @commands.slash_command(
        contexts=GUILD_ONLY,
        name="ии",
        description=f"Управление ИИ {BOT_NAME}",
    )
    @commands.default_member_permissions(administrator=True)
    async def ai_group(self, inter: disnake.ApplicationCommandInteraction):
        pass

    @ai_group.sub_command(name="панель", description="Открыть интерактивную панель управления ИИ")
    async def ai_panel(self, inter: disnake.ApplicationCommandInteraction):
        if not await self._check_admin_access(inter):
            return
        await inter.response.defer(ephemeral=True)
        cfg = await self.get_ai_config(inter.guild_id)
        view = AIControlPanelView(self, inter.author.id, inter.guild_id, inter.channel_id, cfg)
        embed = await view.build_embed(inter.guild)
        await inter.edit_original_response(embed=embed, view=view)

    @ai_group.sub_command(name="настроить", description="Изменить шанс автоответа или статус ИИ")
    async def ai_configure(
        self,
        inter: disnake.ApplicationCommandInteraction,
        auto_reply_chance: Optional[int] = commands.Param(
            name="шанс_автоответа",
            default=None,
            description="Шанс случайного ответа в обычный чат (0-100%, 0 = выкл)",
            ge=0,
            le=100,
        ),
        enabled: Optional[bool] = commands.Param(
            name="включён",
            default=None,
            description="Включить или выключить ИИ на сервере",
        ),
    ):
        if not await self._check_admin_access(inter):
            return
        await inter.response.defer(ephemeral=True)

        updates = {}
        if auto_reply_chance is not None:
            updates["aiAutoReplyChance"] = auto_reply_chance
        if enabled is not None:
            updates["aiEnabled"] = enabled

        saved = True
        if updates:
            saved = await self.update_ai_config(inter.guild_id, **updates)

        cfg = await self.get_ai_config(inter.guild_id)
        view = AIControlPanelView(self, inter.author.id, inter.guild_id, inter.channel_id, cfg)
        embed = await view.build_embed(inter.guild)
        warn = None if saved else "Не удалось сохранить настройки в БД."
        await inter.edit_original_response(content=warn, embed=embed, view=view)

    @ai_group.sub_command(
        name="сброс_памяти",
        description=f"Очистить память диалога {BOT_NAME} в текущем канале",
    )
    async def ai_reset_memory(self, inter: disnake.ApplicationCommandInteraction):
        if not await self._check_admin_access(inter):
            return
        self._clear_channel_memory(inter.channel_id)
        await inter.response.send_message(
            "Память диалога ИИ в этом канале очищена.", ephemeral=True
        )


def setup(bot: commands.Bot):
    bot.add_cog(AIChat(bot))