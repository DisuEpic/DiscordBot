import asyncio
import json
import random
import time
from typing import Any, Dict, List, Optional, Tuple

import disnake
from disnake.ext import commands, tasks

from api import api
from cogs.audit import is_safe_to_restore_role
from config import ACCENT_GOLD, BRAND_COLOR, GUILD_ONLY, TACTICAL_GREEN, UNIFIED_FOOTER, log
from utils import (
    build_log_embed,
    format_user,
    format_voice_time,
    resolve_member_label,
    send_log,
)

MAX_PENDING_ENTRIES = 10000
MAX_COOLDOWN_ENTRIES = 20000
MAX_IMPORT_FILE_BYTES = 2 * 1024 * 1024  # 2 МБ
BATCH_CHUNK_SIZE = 500
IMPORT_CHUNK_SIZE = 200
MAX_LEVEL = 1000
SAFE_MENTIONS = disnake.AllowedMentions.none()


def xp_for_next_level(level: int) -> int:
    lvl = max(0, level)
    return 5 * (lvl * lvl) + 50 * lvl + 100


def total_xp_for_level(level: int) -> int:
    total = 0
    for lvl in range(max(0, min(MAX_LEVEL, level))):
        total += xp_for_next_level(lvl)
    return total


def level_progress(total_xp: int) -> Tuple[int, int, int]:
    """Возвращает (уровень, xp_внутри_уровня, нужно_до_следующего)."""
    lvl = 0
    remaining = max(0, int(total_xp))
    while lvl < MAX_LEVEL:
        needed = xp_for_next_level(lvl)
        if remaining < needed:
            return lvl, remaining, needed
        remaining -= needed
        lvl += 1
    return lvl, remaining, xp_for_next_level(lvl)


def build_progress_bar(current: int, needed: int, width: int = 12) -> str:
    if needed <= 0:
        return "█" * width
    ratio = max(0.0, min(1.0, current / needed))
    filled = int(round(ratio * width))
    return "█" * filled + "░" * (width - filled)


def _normalize_levels_cfg(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    src = raw or {}
    return {
        "enabled": bool(src.get("enabled", False)),
        "xpMin": max(1, min(1000, int(src.get("xpMin", 15)))),
        "xpMax": max(1, min(1000, int(src.get("xpMax", 25)))),
        "cooldownSeconds": max(5, min(3600, int(src.get("cooldownSeconds", 60)))),
        "voiceXpPerMinute": max(0, min(500, int(src.get("voiceXpPerMinute", 5)))),
        "announceChannelId": src.get("announceChannelId"),
        "ignoredChannelIds": [str(cid) for cid in (src.get("ignoredChannelIds") or [])],
        "roleRewards": {
            str(k): str(v) for k, v in (src.get("roleRewards") or {}).items()
            if str(k).isdecimal() and str(v).isdecimal()
        },
    }


def _extract_import_entries(data: Any, preserve_level: bool) -> List[Dict[str, Any]]:
    """Извлекает записи опыта из JSON-массива или обёрток JuniperBot/дашбордов."""
    raw_items: Any = None
    if isinstance(data, list):
        raw_items = data
    elif isinstance(data, dict):
        for key in ("result", "content", "items", "users", "data", "members", "ranking"):
            val = data.get(key)
            if isinstance(val, list):
                raw_items = val
                break

    if not isinstance(raw_items, list):
        raise ValueError("Ожидается JSON-массив участников или объект с полем result/content/items.")

    parsed: Dict[str, Dict[str, Any]] = {}
    for row in raw_items:
        if not isinstance(row, dict):
            continue

        raw_id = (
            row.get("discordId")
            or row.get("userId")
            or row.get("memberId")
            or row.get("id")
        )
        if not raw_id:
            nested = row.get("user") or row.get("member")
            if isinstance(nested, dict):
                raw_id = nested.get("id") or nested.get("userId")

        discord_id = str(raw_id or "").strip()
        if not (discord_id.isascii() and discord_id.isdecimal() and 15 <= len(discord_id) <= 22):
            continue

        def safe_int(val: Any) -> int:
            try:
                return max(0, int(val))
            except (TypeError, ValueError):
                return 0

        raw_level = row.get("level")
        has_level = raw_level is not None
        level = min(MAX_LEVEL, safe_int(raw_level)) if has_level else 0

        total_exp_raw = row.get("totalExp")
        if total_exp_raw is None:
            total_exp_raw = row.get("totalXp")

        local_exp_raw = row.get("levelCurrentExp")
        if local_exp_raw is None:
            local_exp_raw = row.get("exp")
        if local_exp_raw is None:
            local_exp_raw = row.get("xp")

        # В JuniperBot voiceActivity хранится в миллисекундах
        raw_voice_ms = row.get("voiceActivity")
        if raw_voice_ms is not None:
            voice_minutes = safe_int(raw_voice_ms) // 60000
        else:
            voice_minutes = safe_int(row.get("voiceMinutes") or row.get("voice_minutes") or 0)

        if preserve_level and has_level:
            local_xp = safe_int(local_exp_raw)
            needed = xp_for_next_level(level)
            total_xp = total_xp_for_level(level) + (local_xp if local_xp < needed else 0)
            final_level = level
        elif total_exp_raw is not None:
            total_xp = safe_int(total_exp_raw)
            final_level, _, _ = level_progress(total_xp)
        elif local_exp_raw is not None and has_level:
            total_xp = total_xp_for_level(level) + safe_int(local_exp_raw)
            final_level, _, _ = level_progress(total_xp)
        else:
            total_xp = safe_int(local_exp_raw)
            final_level, _, _ = level_progress(total_xp)

        parsed[discord_id] = {
            "discordId": discord_id,
            "totalXp": total_xp,
            "level": final_level,
            "voiceMinutes": voice_minutes,
        }

    return list(parsed.values())


class LeaderboardView(disnake.ui.View):
    def __init__(
        self,
        bot: commands.Bot,
        guild: disnake.Guild,
        initial_data: Dict[str, Any],
        caller_profile: Optional[Dict[str, Any]] = None,
        sort: str = "xp",
    ):
        super().__init__(timeout=180)
        self.bot = bot
        self.guild = guild
        self.caller_profile = caller_profile
        self.sort = sort
        self.page = int(initial_data.get("page") or 1)
        self.total_pages = max(1, int(initial_data.get("totalPages") or 1))
        self._sync_buttons()

    def _sync_buttons(self):
        self.prev_btn.disabled = self.page <= 1
        self.next_btn.disabled = self.page >= self.total_pages
        self.sort_xp_btn.style = (
            disnake.ButtonStyle.primary if self.sort == "xp" else disnake.ButtonStyle.secondary
        )
        self.sort_voice_btn.style = (
            disnake.ButtonStyle.primary if self.sort == "voice" else disnake.ButtonStyle.secondary
        )

    async def build_embed(self, data: Dict[str, Any]) -> disnake.Embed:
        self.page = int(data.get("page") or 1)
        self.total_pages = max(1, int(data.get("totalPages") or 1))
        self._sync_buttons()

        items = data.get("items") or []
        total_users = int(data.get("totalUsers") or len(items))
        start_rank = (self.page - 1) * 10 + 1

        sort_label = "по голосовому онлайну" if self.sort == "voice" else "по опыту"
        desc_lines = [f"Сортировка: **{sort_label}**"]
        if self.caller_profile:
            c_lvl = int(self.caller_profile.get("level") or 0)
            c_xp = int(self.caller_profile.get("totalXp") or 0)
            c_rank = self.caller_profile.get("rank")
            rank_part = f"Твоё место: **#{c_rank}**" if c_rank else "Ты ещё не в рейтинге"
            desc_lines.append(
                f"{rank_part} • Ур. **{c_lvl}** • **{c_xp:,}** XP".replace(",", " ")
            )

        embed = disnake.Embed(
            title=f"Рейтинг участников: {self.guild.name}",
            description="\n".join(desc_lines),
            color=BRAND_COLOR,
        )
        if self.guild.icon:
            embed.set_thumbnail(url=self.guild.icon.url)

        if not items:
            embed.add_field(
                name="Список пуст",
                value="На этой странице пока нет записей.",
                inline=False,
            )
        else:
            for idx, row in enumerate(items, start=start_rank):
                uid = str(row.get("discordId", ""))
                lvl = int(row.get("level") or 0)
                total_xp = int(row.get("totalXp") or 0)
                voice_str = format_voice_time(int(row.get("voiceMinutes") or 0))
                name_str = await resolve_member_label(
                    self.bot, self.guild, uid, prefer_mention=False, plain=True
                )
                xp_fmt = f"{total_xp:,}".replace(",", " ")
                embed.add_field(
                    name=f"#{idx} · {name_str}"[:256],
                    value=f"Уровень: **{lvl}** • Опыт: **{xp_fmt}** • Войс: **{voice_str}**",
                    inline=False,
                )

        embed.set_footer(text=f"Страница {self.page}/{self.total_pages} • Участников в рейтинге: {total_users}")
        return embed

    async def _reload(self, inter: disnake.MessageInteraction, page: int, sort: str):
        await inter.response.defer()
        data = await api.get_level_leaderboard(str(self.guild.id), page=page, limit=10, sort=sort)
        if not data:
            await inter.followup.send("API временно недоступно.", ephemeral=True)
            return
        self.sort = sort
        embed = await self.build_embed(data)
        await inter.edit_original_response(embed=embed, view=self)

    @disnake.ui.button(label="Назад", style=disnake.ButtonStyle.secondary, row=0)
    async def prev_btn(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
        new_page = max(1, self.page - 1)
        await self._reload(inter, new_page, self.sort)

    @disnake.ui.button(label="Вперёд", style=disnake.ButtonStyle.secondary, row=0)
    async def next_btn(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
        new_page = min(self.total_pages, self.page + 1)
        await self._reload(inter, new_page, self.sort)

    @disnake.ui.button(label="По опыту", style=disnake.ButtonStyle.primary, row=0)
    async def sort_xp_btn(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
        if self.sort == "xp":
            await inter.response.defer()
            return
        await self._reload(inter, 1, "xp")

    @disnake.ui.button(label="По войсу", style=disnake.ButtonStyle.secondary, row=0)
    async def sort_voice_btn(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
        if self.sort == "voice":
            await inter.response.defer()
            return
        await self._reload(inter, 1, "voice")


class Levels(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._pending: Dict[Tuple[int, int], Dict[str, int]] = {}
        self._cooldowns: Dict[Tuple[int, int], float] = {}
        self._last_channel: Dict[Tuple[int, int], int] = {}
        self._sync_tasks: Dict[int, asyncio.Task] = {}
        self._startup_synced = False

        self.voice_xp_loop.start()
        self.flush_xp_loop.start()

    def cog_unload(self):
        self.voice_xp_loop.cancel()
        self.flush_xp_loop.cancel()
        for task in list(self._sync_tasks.values()):
            task.cancel()
        self._sync_tasks.clear()

    @commands.Cog.listener()
    async def on_ready(self):
        if self._startup_synced:
            return
        self._startup_synced = True
        await asyncio.sleep(3)
        for guild in list(self.bot.guilds):
            cfg = await api.get_guild_config(str(guild.id)) or {}
            lvl_cfg = _normalize_levels_cfg(cfg.get("levels"))
            if lvl_cfg["roleRewards"]:
                self._schedule_reward_sync(guild, lvl_cfg["roleRewards"])

    def _queue_xp(
        self,
        guild_id: int,
        user_id: int,
        xp: int = 0,
        messages: int = 0,
        voice_minutes: int = 0,
        channel_id: Optional[int] = None,
    ):
        key = (guild_id, user_id)
        if len(self._pending) >= MAX_PENDING_ENTRIES and key not in self._pending:
            return
        entry = self._pending.setdefault(key, {"xp": 0, "messages": 0, "voice_minutes": 0})
        entry["xp"] += xp
        entry["messages"] += messages
        entry["voice_minutes"] += voice_minutes
        if channel_id is not None:
            self._last_channel[key] = channel_id

    @commands.Cog.listener()
    async def on_message(self, message: disnake.Message):
        if message.author.bot or not message.guild:
            return
        content = (message.content or "").strip()
        if len(content) < 2 or content.startswith(("/", "!", ".")):
            return

        cfg = await api.get_guild_config(str(message.guild.id)) or {}
        lvl_cfg = _normalize_levels_cfg(cfg.get("levels"))
        if not lvl_cfg["enabled"]:
            return

        ch_id_str = str(message.channel.id)
        trap_id = (cfg.get("security") or {}).get("trapChannelId")
        log_id = cfg.get("logChannelId")
        if ch_id_str == str(trap_id or "") or ch_id_str == str(log_id or ""):
            return
        if ch_id_str in lvl_cfg["ignoredChannelIds"]:
            return

        now = time.monotonic()
        key = (message.guild.id, message.author.id)
        last_ts = self._cooldowns.get(key, 0.0)
        if now - last_ts < lvl_cfg["cooldownSeconds"]:
            return

        if len(self._cooldowns) > MAX_COOLDOWN_ENTRIES:
            cutoff = now - 3600.0
            self._cooldowns = {k: v for k, v in self._cooldowns.items() if v >= cutoff}
        self._cooldowns[key] = now

        xp_min = min(lvl_cfg["xpMin"], lvl_cfg["xpMax"])
        xp_max = max(lvl_cfg["xpMin"], lvl_cfg["xpMax"])
        self._queue_xp(
            message.guild.id,
            message.author.id,
            xp=random.randint(xp_min, xp_max),
            messages=1,
            channel_id=message.channel.id,
        )

    @tasks.loop(minutes=1.0)
    async def voice_xp_loop(self):
        for guild in list(self.bot.guilds):
            try:
                cfg = await api.get_guild_config(str(guild.id)) or {}
                lvl_cfg = _normalize_levels_cfg(cfg.get("levels"))
                if not lvl_cfg["enabled"] or lvl_cfg["voiceXpPerMinute"] <= 0:
                    continue

                ignored = set(lvl_cfg["ignoredChannelIds"])
                for vc in guild.voice_channels:
                    if vc == guild.afk_channel or str(vc.id) in ignored:
                        continue
                    active = [
                        m for m in vc.members
                        if not m.bot and m.voice and not m.voice.self_deaf and not m.voice.deaf
                    ]
                    if len(active) < 2:
                        continue
                    for member in active:
                        self._queue_xp(
                            guild.id,
                            member.id,
                            xp=lvl_cfg["voiceXpPerMinute"],
                            voice_minutes=1,
                        )
            except Exception:
                log.exception("Ошибка начисления голосового опыта для сервера %s", guild.id)
            await asyncio.sleep(0)

    @voice_xp_loop.before_loop
    async def before_voice_xp_loop(self):
        await self.bot.wait_until_ready()

    @tasks.loop(seconds=60.0)
    async def flush_xp_loop(self):
        if not self._pending:
            return

        by_guild: Dict[int, List[Tuple[int, Dict[str, int]]]] = {}
        for (gid, uid), delta in list(self._pending.items()):
            self._pending.pop((gid, uid), None)
            by_guild.setdefault(gid, []).append((uid, delta))

        for guild_id, rows in by_guild.items():
            guild = self.bot.get_guild(guild_id)
            cfg = await api.get_guild_config(str(guild_id)) or {} if guild else {}
            lvl_cfg = _normalize_levels_cfg(cfg.get("levels"))

            for i in range(0, len(rows), BATCH_CHUNK_SIZE):
                chunk = rows[i : i + BATCH_CHUNK_SIZE]
                payload = [
                    {
                        "discordId": str(uid),
                        "addXp": d["xp"],
                        "addMessages": d["messages"],
                        "addVoiceMinutes": d["voice_minutes"],
                    }
                    for uid, d in chunk
                ]
                result = await api.add_xp_batch(str(guild_id), payload)
                if result is None:
                    for uid, d in chunk:
                        self._queue_xp(
                            guild_id,
                            uid,
                            xp=d["xp"],
                            messages=d["messages"],
                            voice_minutes=d["voice_minutes"],
                        )
                    continue

                if not guild:
                    continue

                for item in result:
                    try:
                        new_lvl = int(item.get("newLevel", 0))
                        old_lvl = int(item.get("oldLevel", 0))
                        uid_str = str(item.get("discordId", ""))
                        if new_lvl > old_lvl and uid_str.isdecimal():
                            await self._handle_level_up(guild, int(uid_str), new_lvl, lvl_cfg)
                    except Exception:
                        log.exception("Ошибка обработки повышения уровня на сервере %s", guild_id)
                await asyncio.sleep(0)

    @flush_xp_loop.before_loop
    async def before_flush_xp_loop(self):
        await self.bot.wait_until_ready()

    @staticmethod
    def _compute_reward_diff(
        guild: disnake.Guild,
        member: disnake.Member,
        level: int,
        rewards: Dict[str, str],
    ) -> Tuple[Optional[disnake.Role], List[disnake.Role]]:
        """Возвращает (высшая_новая_роль_или_None, старые_награды_для_снятия)."""
        if not rewards:
            return None, []

        bot_top_role = guild.me.top_role if guild.me else None
        parsed: List[Tuple[int, disnake.Role]] = []
        for req_str, role_id_str in rewards.items():
            if not (req_str.isdecimal() and role_id_str.isdecimal()):
                continue
            role = guild.get_role(int(role_id_str))
            if role and is_safe_to_restore_role(role, bot_top_role):
                parsed.append((int(req_str), role))

        if not parsed:
            return None, []

        earned = [(req_lvl, role) for req_lvl, role in parsed if level >= req_lvl]
        target_role = max(earned, key=lambda item: item[0])[1] if earned else None

        all_reward_roles = {role for _, role in parsed}
        to_remove = [
            role for role in member.roles
            if role in all_reward_roles and role != target_role
        ]
        to_add = target_role if (target_role is not None and target_role not in member.roles) else None
        return to_add, to_remove

    async def _grant_reward_roles(
        self, guild: disnake.Guild, member: disnake.Member, level: int, rewards: Dict[str, str]
    ) -> List[disnake.Role]:
        to_add, to_remove = self._compute_reward_diff(guild, member, level, rewards)
        granted: List[disnake.Role] = []

        if to_remove:
            try:
                await member.remove_roles(*to_remove, reason=f"Смена роли за достижение {level} уровня")
            except disnake.HTTPException:
                pass

        if to_add is not None:
            try:
                await member.add_roles(to_add, reason=f"Награда за достижение {level} уровня")
                granted.append(to_add)
            except disnake.HTTPException:
                pass

        return granted

    async def _sync_guild_rewards(self, guild: disnake.Guild, rewards: Dict[str, str]):
        if not rewards:
            return

        page = 1
        total_pages = 1
        try:
            while page <= total_pages:
                data = await api.get_level_leaderboard(str(guild.id), page=page, limit=25, sort="xp")
                if not data:
                    break
                total_pages = max(1, int(data.get("totalPages") or 1))
                for row in data.get("items") or []:
                    uid_str = str(row.get("discordId") or "")
                    if not uid_str.isdecimal():
                        continue
                    member = guild.get_member(int(uid_str))
                    if not member or member.bot:
                        continue

                    lvl = int(row.get("level") or 0)
                    to_add, to_remove = self._compute_reward_diff(guild, member, lvl, rewards)
                    changed = False

                    if to_remove:
                        try:
                            await member.remove_roles(*to_remove, reason="Автосинхронизация наград за уровень")
                            changed = True
                        except disnake.HTTPException:
                            pass

                    if to_add is not None:
                        try:
                            await member.add_roles(to_add, reason="Автосинхронизация наград за уровень")
                            changed = True
                        except disnake.HTTPException:
                            pass

                    if changed:
                        await asyncio.sleep(0.35)
                page += 1
                await asyncio.sleep(0)
        except asyncio.CancelledError:
            pass
        finally:
            self._sync_tasks.pop(guild.id, None)

    def _schedule_reward_sync(self, guild: disnake.Guild, rewards: Dict[str, str]):
        if not rewards:
            return
        old_task = self._sync_tasks.get(guild.id)
        if old_task and not old_task.done():
            old_task.cancel()
        self._sync_tasks[guild.id] = asyncio.create_task(
            self._sync_guild_rewards(guild, dict(rewards))
        )

    async def _handle_level_up(
        self, guild: disnake.Guild, user_id: int, new_level: int, lvl_cfg: Dict[str, Any]
    ):
        member = guild.get_member(user_id)
        if not member:
            return

        granted = await self._grant_reward_roles(guild, member, new_level, lvl_cfg["roleRewards"])

        target_channel: Optional[disnake.TextChannel] = None
        ann_id = lvl_cfg.get("announceChannelId")
        if ann_id and str(ann_id).isdecimal():
            ch = guild.get_channel(int(ann_id))
            if isinstance(ch, disnake.TextChannel):
                target_channel = ch

        if target_channel is None:
            last_ch_id = self._last_channel.get((guild.id, user_id))
            if last_ch_id:
                ch = guild.get_channel(last_ch_id)
                if isinstance(ch, disnake.TextChannel):
                    target_channel = ch

        if target_channel is None:
            return

        text = f"{member.mention} достиг **{new_level}** уровня."
        if granted:
            roles_str = ", ".join(r.mention for r in granted)
            text += f"\nНовая роль: {roles_str}"

        try:
            await target_channel.send(text, allowed_mentions=SAFE_MENTIONS)
        except disnake.HTTPException:
            pass

    @commands.slash_command(
        contexts=GUILD_ONLY,
        name="уровни",
        description="Система опыта, уровней и рейтинга сервера",
    )
    async def levels_group(self, inter: disnake.ApplicationCommandInteraction):
        pass

    @levels_group.sub_command(
        name="ранг",
        description="Показать уровень и прогресс участника",
    )
    async def rank_cmd(
        self,
        inter: disnake.ApplicationCommandInteraction,
        member: Optional[disnake.Member] = commands.Param(
            name="участник", default=None, description="Чей уровень показать"
        ),
    ):
        await inter.response.defer()
        target = member or inter.author
        profile = await api.get_level_profile(str(inter.guild_id), str(target.id))

        total_xp = int(profile.get("totalXp", 0)) if profile else 0
        messages = int(profile.get("messages", 0)) if profile else 0
        voice_min = int(profile.get("voiceMinutes", 0)) if profile else 0
        rank_pos = profile.get("rank") if profile else None

        lvl, xp_in_lvl, needed = level_progress(total_xp)
        bar = build_progress_bar(xp_in_lvl, needed)
        rank_text = f"#{rank_pos}" if rank_pos else "Нет в рейтинге"

        embed = disnake.Embed(
            title=f"Уровень участника: {target.display_name}",
            color=BRAND_COLOR,
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="Уровень", value=f"**{lvl}**", inline=True)
        embed.add_field(name="Место в топе", value=f"**{rank_text}**", inline=True)
        embed.add_field(name="Всего опыта", value=f"`{total_xp:,}` XP".replace(",", " "), inline=True)
        embed.add_field(
            name="Прогресс до следующего уровня",
            value=f"`{bar}` `{xp_in_lvl}/{needed}` XP",
            inline=False,
        )
        embed.add_field(name="Сообщений учтено", value=f"`{messages}`", inline=True)
        embed.add_field(name="В голосовых каналах", value=f"`{format_voice_time(voice_min)}`", inline=True)
        embed.set_footer(text=UNIFIED_FOOTER)
        await inter.edit_original_response(embed=embed)

    @levels_group.sub_command(
        name="топ",
        description="Показать таблицу лидеров по опыту",
    )
    async def leaderboard_cmd(
        self,
        inter: disnake.ApplicationCommandInteraction,
        page: int = commands.Param(
            name="страница", default=1, description="Номер страницы", ge=1, le=500
        ),
        sort: str = commands.Param(
            name="сортировка",
            default="xp",
            choices={"По опыту": "xp", "По войсу": "voice"},
            description="Способ сортировки",
        ),
    ):
        await inter.response.defer()
        data, caller_profile = await asyncio.gather(
            api.get_level_leaderboard(str(inter.guild_id), page=page, limit=10, sort=sort),
            api.get_level_profile(str(inter.guild_id), str(inter.author.id)),
        )
        if not data:
            await inter.edit_original_response(content="API временно недоступно или рейтинг ещё пуст.")
            return

        view = LeaderboardView(self.bot, inter.guild, data, caller_profile=caller_profile, sort=sort)
        embed = await view.build_embed(data)
        await inter.edit_original_response(embed=embed, view=view)

    @levels_group.sub_command(
        name="настроить",
        description="Настроить систему опыта (только администраторы)",
    )
    @commands.has_guild_permissions(administrator=True)
    async def configure_cmd(
        self,
        inter: disnake.ApplicationCommandInteraction,
        enabled: Optional[bool] = commands.Param(
            name="включена", default=None, description="Включить или выключить систему опыта"
        ),
        xp_min: Optional[int] = commands.Param(
            name="опыт_мин", default=None, description="Минимум XP за сообщение", ge=1, le=500
        ),
        xp_max: Optional[int] = commands.Param(
            name="опыт_макс", default=None, description="Максимум XP за сообщение", ge=1, le=500
        ),
        cooldown: Optional[int] = commands.Param(
            name="кулдаун", default=None, description="Кулдаун между начислениями (сек.)", ge=5, le=3600
        ),
        voice_xp: Optional[int] = commands.Param(
            name="опыт_войс", default=None, description="XP за минуту в войсе (0 = выкл)", ge=0, le=200
        ),
        announce_channel: Optional[disnake.TextChannel] = commands.Param(
            name="канал_уведомлений", default=None, description="Канал для сообщений о повышении уровня"
        ),
        reset_announce_channel: bool = commands.Param(
            name="сбросить_канал", default=False, description="Писать о повышении уровня в текущий канал"
        ),
    ):
        await inter.response.defer(ephemeral=True)
        guild_id = str(inter.guild_id)
        cfg = await api.get_guild_config_for_update(guild_id)
        if cfg is None:
            await inter.edit_original_response(content="API не вернуло настройки. Повтори попытку.")
            return

        lvl = _normalize_levels_cfg(cfg.get("levels"))
        if enabled is not None:
            lvl["enabled"] = enabled
        if xp_min is not None:
            lvl["xpMin"] = xp_min
        if xp_max is not None:
            lvl["xpMax"] = xp_max
        if lvl["xpMin"] > lvl["xpMax"]:
            lvl["xpMin"], lvl["xpMax"] = lvl["xpMax"], lvl["xpMin"]
        if cooldown is not None:
            lvl["cooldownSeconds"] = cooldown
        if voice_xp is not None:
            lvl["voiceXpPerMinute"] = voice_xp
        if reset_announce_channel:
            lvl["announceChannelId"] = None
        elif announce_channel is not None:
            lvl["announceChannelId"] = str(announce_channel.id)

        if not await api.update_levels_config(guild_id, lvl):
            await inter.edit_original_response(content="API не подтвердило сохранение настроек опыта.")
            return

        ann_text = f"<#{lvl['announceChannelId']}>" if lvl["announceChannelId"] else "Текущий канал"
        ignored_text = (
            ", ".join(f"<#{cid}>" for cid in lvl["ignoredChannelIds"][:10])
            if lvl["ignoredChannelIds"] else "Нет"
        )
        rewards_text = (
            "\n".join(
                f"• Ур. **{req}** → <@&{rid}>"
                for req, rid in sorted(lvl["roleRewards"].items(), key=lambda x: int(x[0]))
            )[:1000]
            if lvl["roleRewards"] else "Не настроены"
        )

        embed = disnake.Embed(title="Настройки системы опыта", color=TACTICAL_GREEN)
        embed.add_field(name="Статус", value="Включена" if lvl["enabled"] else "Выключена", inline=True)
        embed.add_field(name="XP за сообщение", value=f"`{lvl['xpMin']}–{lvl['xpMax']}`", inline=True)
        embed.add_field(name="Кулдаун", value=f"`{lvl['cooldownSeconds']}` сек.", inline=True)
        embed.add_field(name="XP за минуту в войсе", value=f"`{lvl['voiceXpPerMinute']}`", inline=True)
        embed.add_field(name="Канал уведомлений", value=ann_text, inline=True)
        embed.add_field(name="Игнорируемые каналы", value=ignored_text, inline=False)
        embed.add_field(name="Роли за уровни", value=rewards_text, inline=False)
        embed.set_footer(text=UNIFIED_FOOTER)
        await inter.edit_original_response(embed=embed)

    @levels_group.sub_command(
        name="награда",
        description="Привязать или убрать роль за достижение уровня",
    )
    @commands.has_guild_permissions(administrator=True)
    async def reward_cmd(
        self,
        inter: disnake.ApplicationCommandInteraction,
        level: int = commands.Param(
            name="уровень", description="Уровень, на котором выдаётся роль", ge=1, le=MAX_LEVEL
        ),
        role: Optional[disnake.Role] = commands.Param(
            name="роль", default=None, description="Роль-награда (оставь пустым, чтобы удалить награду)"
        ),
    ):
        await inter.response.defer(ephemeral=True)
        guild_id = str(inter.guild_id)
        cfg = await api.get_guild_config_for_update(guild_id)
        if cfg is None:
            await inter.edit_original_response(content="API не вернуло настройки.")
            return

        lvl = _normalize_levels_cfg(cfg.get("levels"))
        lvl_key = str(level)

        if role is None:
            if lvl_key not in lvl["roleRewards"]:
                await inter.edit_original_response(content=f"Для уровня **{level}** награда не задана.")
                return
            lvl["roleRewards"].pop(lvl_key, None)
            msg = f"Награда для уровня **{level}** удалена."
        else:
            bot_top = inter.guild.me.top_role if inter.guild.me else None
            if not is_safe_to_restore_role(role, bot_top):
                await inter.edit_original_response(
                    content="Эту роль нельзя назначить наградой (системная, выше бота или с опасными правами)."
                )
                return
            lvl["roleRewards"][lvl_key] = str(role.id)
            msg = f"За достижение **{level}** уровня будет выдаваться роль {role.mention}. Синхронизация запущена."

        if not await api.update_levels_config(guild_id, lvl):
            await inter.edit_original_response(content="API не подтвердило сохранение.")
            return
        await inter.edit_original_response(content=msg, allowed_mentions=SAFE_MENTIONS)
        if role is not None:
            self._schedule_reward_sync(inter.guild, lvl["roleRewards"])

    @levels_group.sub_command(
        name="игнор",
        description="Добавить или убрать канал из исключений начисления опыта",
    )
    @commands.has_guild_permissions(administrator=True)
    async def ignore_channel_cmd(
        self,
        inter: disnake.ApplicationCommandInteraction,
        channel: disnake.abc.GuildChannel = commands.Param(
            name="канал", description="Текстовый или голосовой канал"
        ),
    ):
        await inter.response.defer(ephemeral=True)
        guild_id = str(inter.guild_id)
        cfg = await api.get_guild_config_for_update(guild_id)
        if cfg is None:
            await inter.edit_original_response(content="API не вернуло настройки.")
            return

        lvl = _normalize_levels_cfg(cfg.get("levels"))
        cid_str = str(channel.id)
        if cid_str in lvl["ignoredChannelIds"]:
            lvl["ignoredChannelIds"].remove(cid_str)
            msg = f"Канал {channel.mention} снова учитывается для опыта."
        else:
            lvl["ignoredChannelIds"].append(cid_str)
            msg = f"Канал {channel.mention} добавлен в исключения."

        if not await api.update_levels_config(guild_id, lvl):
            await inter.edit_original_response(content="API не подтвердило сохранение.")
            return
        await inter.edit_original_response(content=msg, allowed_mentions=SAFE_MENTIONS)

    @levels_group.sub_command(
        name="изменить",
        description="Выдать, снять, задать или сбросить опыт участника",
    )
    @commands.has_guild_permissions(administrator=True)
    async def edit_xp_cmd(
        self,
        inter: disnake.ApplicationCommandInteraction,
        action: str = commands.Param(
            name="действие",
            choices={
                "Прибавить XP": "add",
                "Снять XP": "remove",
                "Установить точный XP": "set",
                "Установить уровень": "set_level",
                "Сбросить в 0": "reset",
            },
        ),
        member: disnake.Member = commands.Param(name="участник", description="Кому изменить опыт"),
        amount: int = commands.Param(name="значение", default=0, description="Количество XP или уровень", ge=0, le=100_000_000),
    ):
        await inter.response.defer(ephemeral=True)
        guild_id = str(inter.guild_id)
        current = await api.get_level_profile(guild_id, str(member.id))
        cur_xp = int(current.get("totalXp", 0)) if current else 0

        if action == "add":
            new_xp = cur_xp + amount
        elif action == "remove":
            new_xp = max(0, cur_xp - amount)
        elif action == "set":
            new_xp = amount
        elif action == "set_level":
            new_xp = total_xp_for_level(min(MAX_LEVEL, amount))
        else:
            new_xp = 0

        new_lvl, _, _ = level_progress(new_xp)
        if not await api.set_user_xp(guild_id, str(member.id), new_xp, new_lvl):
            await inter.edit_original_response(content="API не подтвердило изменение опыта.")
            return

        cfg = await api.get_guild_config(guild_id) or {}
        lvl_cfg = _normalize_levels_cfg(cfg.get("levels"))
        await self._grant_reward_roles(inter.guild, member, new_lvl, lvl_cfg["roleRewards"])

        await inter.edit_original_response(
            content=f"Для {member.mention} установлено: **{new_lvl}** ур. (`{new_xp:,}` XP).".replace(",", " "),
            allowed_mentions=SAFE_MENTIONS,
        )

        embed = build_log_embed(
            inter.guild,
            "Изменение опыта участника",
            ACCENT_GOLD,
            subject_icon_url=member.display_avatar.url,
        )
        embed.add_field(
            name="Информация",
            value=f"**Участник:** {format_user(member)}\n**Было:** `{cur_xp}` XP\n**Стало:** `{new_xp}` XP (Ур. `{new_lvl}`)",
            inline=False,
        )
        embed.add_field(name="Модератор", value=format_user(inter.author), inline=False)
        await send_log(inter.guild, embed)

    @levels_group.sub_command(
        name="импорт_файл",
        description="Импортировать опыт из JSON-файла (JuniperBot / резервная копия)",
    )
    @commands.has_guild_permissions(administrator=True)
    async def import_file_cmd(
        self,
        inter: disnake.ApplicationCommandInteraction,
        file: disnake.Attachment = commands.Param(
            name="файл", description="JSON-файл с рейтингом участников (до 2 МБ)"
        ),
        mode: str = commands.Param(
            name="режим",
            default="max",
            choices={
                "Взять максимум (безопасно)": "max",
                "Перезаписать": "replace",
                "Прибавить к текущему": "add",
            },
        ),
        preserve_level: bool = commands.Param(
            name="сохранить_уровень",
            default=True,
            description="Пересчитать XP так, чтобы у участников сохранился точный уровень",
        ),
    ):
        await inter.response.defer(ephemeral=True)
        if not file.filename.lower().endswith(".json"):
            await inter.edit_original_response(content="Поддерживаются только файлы `.json`.")
            return
        if file.size > MAX_IMPORT_FILE_BYTES:
            await inter.edit_original_response(content="Файл слишком большой (максимум 2 МБ).")
            return

        try:
            raw_bytes = await file.read()
            data = json.loads(raw_bytes.decode("utf-8"))
            entries = _extract_import_entries(data, preserve_level=preserve_level)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            await inter.edit_original_response(content=f"Не удалось разобрать JSON: {error}")
            return

        if not entries:
            await inter.edit_original_response(content="В файле не найдено подходящих записей участников.")
            return

        imported_total = 0
        for i in range(0, len(entries), IMPORT_CHUNK_SIZE):
            chunk = entries[i : i + IMPORT_CHUNK_SIZE]
            count = await api.import_levels_batch(str(inter.guild_id), mode, chunk)
            if count is None:
                await inter.edit_original_response(
                    content=f"Ошибка API при импорте (успешно загружено: {imported_total} из {len(entries)})."
                )
                return
            imported_total += count
            await asyncio.sleep(0.1)

        await inter.edit_original_response(
            content=f"Импорт завершён. Обработано записей: **{imported_total}** (режим: `{mode}`). Награды синхронизируются."
        )

        cfg = await api.get_guild_config(str(inter.guild_id)) or {}
        lvl_cfg = _normalize_levels_cfg(cfg.get("levels"))
        self._schedule_reward_sync(inter.guild, lvl_cfg["roleRewards"])

        embed = build_log_embed(inter.guild, "Импорт опыта", TACTICAL_GREEN)
        embed.add_field(
            name="Информация",
            value=f"**Файл:** `{file.filename}`\n**Режим:** `{mode}`\n**Импортировано:** `{imported_total}` записей",
            inline=False,
        )
        embed.add_field(name="Модератор", value=format_user(inter.author), inline=False)
        await send_log(inter.guild, embed)


def setup(bot: commands.Bot):
    bot.add_cog(Levels(bot))