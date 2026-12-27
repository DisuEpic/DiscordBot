using DiscordBot_API.Data;
using DiscordBot_API.DTO;
using DiscordBot_API.Helpers;
using DiscordBot_API.Models;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace DiscordBot_API.Controllers;

[ApiController]
[Route("api/[controller]")]
public class LevelsController : ControllerBase
{
    private const int MaxLevel = 1000;
    private const int MaxBatchSize = 500;
    private readonly AppDbContext _context;

    public LevelsController(AppDbContext context) => _context = context;

    private static long XpForNextLevel(int level)
    {
        long lvl = Math.Max(0, level);
        return 5L * lvl * lvl + 50L * lvl + 100L;
    }

    private static int LevelFromTotalXp(long totalXp)
    {
        var level = 0;
        var remaining = Math.Max(0L, totalXp);
        while (level < MaxLevel)
        {
            var needed = XpForNextLevel(level);
            if (remaining < needed)
                return level;
            remaining -= needed;
            level++;
        }
        return level;
    }

    [HttpPost("{guildId}/batch")]
    public async Task<IActionResult> AddXpBatch(string guildId, [FromBody] List<XpBatchItemRequest> items)
    {
        if (!Snowflake.IsValid(guildId))
            return BadRequest(new { message = "Некорректный GuildId." });

        if (items == null || items.Count == 0)
            return Ok(new List<XpBatchItemResult>());

        if (items.Count > MaxBatchSize)
            return BadRequest(new { message = $"Слишком большой пакет (максимум {MaxBatchSize})." });

        // Агрегируем дубли по DiscordId на случай повторных записей в пакете
        var aggregated = new Dictionary<string, (long xp, int messages, int voiceMinutes)>();
        foreach (var item in items)
        {
            if (!Snowflake.IsValid(item.DiscordId))
                continue;

            var addXp = Math.Clamp(item.AddXp, 0, 1_000_000);
            var addMessages = Math.Clamp(item.AddMessages, 0, 10_000);
            var addVoice = Math.Clamp(item.AddVoiceMinutes, 0, 1_440);
            if (addXp == 0 && addMessages == 0 && addVoice == 0)
                continue;

            if (aggregated.TryGetValue(item.DiscordId, out var cur))
                aggregated[item.DiscordId] = (cur.xp + addXp, cur.messages + addMessages, cur.voiceMinutes + addVoice);
            else
                aggregated[item.DiscordId] = (addXp, addMessages, addVoice);
        }

        if (aggregated.Count == 0)
            return Ok(new List<XpBatchItemResult>());

        var targetIds = aggregated.Keys.ToList();
        var existing = await _context.UserLevels
            .Where(u => u.GuildId == guildId && targetIds.Contains(u.DiscordId))
            .ToDictionaryAsync(u => u.DiscordId);

        var now = DateTime.UtcNow;
        var results = new List<XpBatchItemResult>(aggregated.Count);

        foreach (var (discordId, delta) in aggregated)
        {
            if (!existing.TryGetValue(discordId, out var user))
            {
                user = new UserLevel
                {
                    GuildId = guildId,
                    DiscordId = discordId,
                    TotalXp = 0,
                    Level = 0
                };
                _context.UserLevels.Add(user);
            }

            var oldLevel = user.Level;
            user.TotalXp += delta.xp;
            user.Messages += delta.messages;
            user.VoiceMinutes += delta.voiceMinutes;
            user.Level = LevelFromTotalXp(user.TotalXp);
            user.UpdatedAt = now;

            results.Add(new XpBatchItemResult(discordId, oldLevel, user.Level, user.TotalXp));
        }

        await _context.SaveChangesAsync();
        return Ok(results);
    }

    [HttpGet("{guildId}/{discordId}")]
    public async Task<IActionResult> GetUserLevel(string guildId, string discordId)
    {
        if (!Snowflake.IsValid(guildId) || !Snowflake.IsValid(discordId))
            return BadRequest(new { message = "Некорректный GuildId или DiscordId." });

        var user = await _context.UserLevels
            .AsNoTracking()
            .FirstOrDefaultAsync(u => u.GuildId == guildId && u.DiscordId == discordId);

        if (user == null)
            return NotFound(new { message = "Профиль опыта не найден." });

        var higherCount = await _context.UserLevels
            .AsNoTracking()
            .CountAsync(u => u.GuildId == guildId &&
                             (u.TotalXp > user.TotalXp ||
                              (u.TotalXp == user.TotalXp && string.Compare(u.DiscordId, user.DiscordId) < 0)));

        var dto = new UserLevelDto(
            user.DiscordId,
            user.TotalXp,
            user.Level,
            user.Messages,
            user.VoiceMinutes,
            higherCount + 1);

        return Ok(dto);
    }

    [HttpGet("{guildId}/top")]
    public async Task<IActionResult> GetLeaderboard(
        string guildId,
        [FromQuery] int page = 1,
        [FromQuery] int limit = 10,
        [FromQuery] string sort = "xp")
    {
        if (!Snowflake.IsValid(guildId))
            return BadRequest(new { message = "Некорректный GuildId." });

        page = Math.Max(1, page);
        limit = Math.Clamp(limit, 1, 25);
        var byVoice = string.Equals(sort, "voice", StringComparison.OrdinalIgnoreCase);

        var query = _context.UserLevels
            .AsNoTracking()
            .Where(u => u.GuildId == guildId);

        var totalUsers = await query.CountAsync();
        var totalPages = Math.Max(1, (int)Math.Ceiling(totalUsers / (double)limit));
        if (page > totalPages)
            page = totalPages;

        var ordered = byVoice
            ? query.OrderByDescending(u => u.VoiceMinutes).ThenByDescending(u => u.TotalXp).ThenBy(u => u.DiscordId)
            : query.OrderByDescending(u => u.TotalXp).ThenBy(u => u.DiscordId);

        var items = await ordered
            .Skip((page - 1) * limit)
            .Take(limit)
            .Select(u => new LeaderboardItemDto(u.DiscordId, u.TotalXp, u.Level, u.Messages, u.VoiceMinutes))
            .ToListAsync();

        return Ok(new LeaderboardResponseDto(page, totalPages, totalUsers, items));
    }
    [HttpPut("{guildId}/{discordId}")]
    public async Task<IActionResult> SetUserXp(
        string guildId,
        string discordId,
        [FromBody] SetUserXpRequest request)
    {
        if (!Snowflake.IsValid(guildId) || !Snowflake.IsValid(discordId))
            return BadRequest(new { message = "Некорректный GuildId или DiscordId." });

        var totalXp = Math.Max(0L, request.TotalXp);
        var level = LevelFromTotalXp(totalXp);

        var user = await _context.UserLevels
            .FirstOrDefaultAsync(u => u.GuildId == guildId && u.DiscordId == discordId);

        if (user == null)
        {
            user = new UserLevel
            {
                GuildId = guildId,
                DiscordId = discordId
            };
            _context.UserLevels.Add(user);
        }

        user.TotalXp = totalXp;
        user.Level = level;
        user.UpdatedAt = DateTime.UtcNow;

        await _context.SaveChangesAsync();
        return Ok(new { discordId = user.DiscordId, totalXp = user.TotalXp, level = user.Level });
    }

    [HttpPost("{guildId}/import")]
    public async Task<IActionResult> ImportLevels(string guildId, [FromBody] ImportLevelsRequest request)
    {
        if (!Snowflake.IsValid(guildId))
            return BadRequest(new { message = "Некорректный GuildId." });

        var mode = (request.Mode ?? "max").Trim().ToLowerInvariant();
        if (mode is not ("max" or "replace" or "add"))
            return BadRequest(new { message = "Некорректный режим импорта (допустимо: max, replace, add)." });

        if (request.Items == null || request.Items.Count == 0)
            return Ok(new { imported = 0 });

        if (request.Items.Count > MaxBatchSize)
            return BadRequest(new { message = $"Слишком большой пакет импорта (максимум {MaxBatchSize})." });

        var dedup = new Dictionary<string, ImportLevelItemRequest>();
        foreach (var item in request.Items)
        {
            if (Snowflake.IsValid(item.DiscordId))
                dedup[item.DiscordId] = item;
        }

        if (dedup.Count == 0)
            return Ok(new { imported = 0 });

        var ids = dedup.Keys.ToList();
        var existing = await _context.UserLevels
            .Where(u => u.GuildId == guildId && ids.Contains(u.DiscordId))
            .ToDictionaryAsync(u => u.DiscordId);

        var now = DateTime.UtcNow;
        foreach (var (discordId, item) in dedup)
        {
            var incomingXp = Math.Max(0L, item.TotalXp);
            var incomingVoice = Math.Max(0, item.VoiceMinutes);

            if (!existing.TryGetValue(discordId, out var user))
            {
                user = new UserLevel
                {
                    GuildId = guildId,
                    DiscordId = discordId,
                    TotalXp = incomingXp,
                    Level = LevelFromTotalXp(incomingXp),
                    VoiceMinutes = incomingVoice,
                    UpdatedAt = now
                };
                _context.UserLevels.Add(user);
                continue;
            }

            switch (mode)
            {
                case "replace":
                    user.TotalXp = incomingXp;
                    user.VoiceMinutes = incomingVoice;
                    break;
                case "add":
                    user.TotalXp += incomingXp;
                    user.VoiceMinutes += incomingVoice;
                    break;
                default: // max
                    if (incomingXp > user.TotalXp)
                        user.TotalXp = incomingXp;
                    if (incomingVoice > user.VoiceMinutes)
                        user.VoiceMinutes = incomingVoice;
                    break;
            }

            user.Level = LevelFromTotalXp(user.TotalXp);
            user.UpdatedAt = now;
        }

        await _context.SaveChangesAsync();
        return Ok(new { imported = dedup.Count });
    }
}