namespace DiscordBot_API.DTO;

public record VerifyRequest(string GuildId, string DiscordId);
public record UpdateRoleRequest(string RoleId, bool Add);
public record BatchUpdateRolesRequest(List<string>? AddRoleIds, List<string>? RemoveRoleIds);

// --- МОДУЛЬНЫЕ ЗАПРОСЫ НА ОБНОВЛЕНИЕ (PUT) ---

public record UpdateGeneralConfigRequest(
    string? LogChannelId);

public record UpdateSecurityConfigRequest(
    string? VerificationRoleId,
    string? TrapChannelId,
    bool? UseCaptcha = true,
    bool? AutoKickUnverified = false,
    int? VerifyTimeoutMinutes = 10);

public record UpdateWelcomeConfigRequest(
    string? ChannelId,
    string? Title,
    string? Description);

public record UpdateVoiceConfigRequest(
    string? GeneratorChannelId,
    string? RoomTemplate);

public record UpdateAiConfigRequest(
    bool? Enabled = true,
    string? Provider = "auto",
    int? AutoReplyChance = 0,
    string? CustomScenario = null,
    string? CustomRules = null);

// --- RESPONSE DTO (ЧТО ОТДАЕТ GET /api/config/{guildId}) ---

public record SecurityConfigDto(
    string? VerificationRoleId,
    string? TrapChannelId,
    bool UseCaptcha,
    bool AutoKickUnverified,
    int VerifyTimeoutMinutes,
    AutomodConfigDto? Automod = null);

public record AutomodScopeDto(string Mode, string[] ChannelIds);

public record AutomodConfigDto(
    bool? Invites,
    bool? Spam,
    bool? Mentions,
    Dictionary<string, AutomodScopeDto?> Scopes);

public record UpdateAutomodFilterRequest(
    bool? Enabled,
    AutomodScopeDto? Scope = null);
public record WelcomeConfigDto(
    string? ChannelId,
    string? Title,
    string? Description);

public record VoiceConfigDto(
    string? GeneratorChannelId,
    string? RoomTemplate);

public record AiConfigDto(
    bool Enabled,
    string Provider,
    int AutoReplyChance,
    string? CustomScenario,
    string? CustomRules);
public record UpdateStatsConfigRequest(
    bool? Enabled = false,
    string? Style = "en",
    string? CategoryId = null,
    string? AllMembersChannelId = null,
    string? MembersChannelId = null,
    string? BotsChannelId = null,
    string? ChannelsChannelId = null,
    string? RolesChannelId = null,
    string? VoiceChannelId = null);

public record StatsConfigDto(
    bool Enabled,
    string Style,
    string? CategoryId,
    string? AllMembersChannelId,
    string? MembersChannelId,
    string? BotsChannelId,
    string? ChannelsChannelId,
    string? RolesChannelId,
    string? VoiceChannelId);

public record GuildConfigDto(
    string GuildId,
    string? LogChannelId,
    bool IsPremium,
    DateTime? PremiumUntil,
    SecurityConfigDto Security,
    WelcomeConfigDto Welcome,
    VoiceConfigDto Voice,
    AiConfigDto Ai,
    StatsConfigDto Stats,
    LevelsConfigDto Levels,
    TicketsConfigDto Tickets);
public record UpdateLevelsConfigRequest(
    bool? Enabled = false,
    int? XpMin = 15,
    int? XpMax = 25,
    int? CooldownSeconds = 60,
    int? VoiceXpPerMinute = 5,
    string? AnnounceChannelId = null,
    List<string>? IgnoredChannelIds = null,
    Dictionary<string, string>? RoleRewards = null);

public record LevelsConfigDto(
    bool Enabled,
    int XpMin,
    int XpMax,
    int CooldownSeconds,
    int VoiceXpPerMinute,
    string? AnnounceChannelId,
    List<string> IgnoredChannelIds,
    Dictionary<string, string> RoleRewards);

public record XpBatchItemRequest(
    string DiscordId,
    int AddXp = 0,
    int AddMessages = 0,
    int AddVoiceMinutes = 0);

public record XpBatchItemResult(
    string DiscordId,
    int OldLevel,
    int NewLevel,
    long TotalXp);

public record UserLevelDto(
    string DiscordId,
    long TotalXp,
    int Level,
    int Messages,
    int VoiceMinutes,
    int Rank);

public record LeaderboardItemDto(
    string DiscordId,
    long TotalXp,
    int Level,
    int Messages,
    int VoiceMinutes);

public record LeaderboardResponseDto(
    int Page,
    int TotalPages,
    int TotalUsers,
    List<LeaderboardItemDto> Items);

public record SetUserXpRequest(long TotalXp, int Level);

public record ImportLevelItemRequest(
    string DiscordId,
    long TotalXp,
    int Level,
    int VoiceMinutes = 0);
public record UpdateTicketsConfigRequest(
    bool? Enabled = false,
    string? CategoryId = null,
    string? SupportRoleId = null,
    string? LogChannelId = null,
    int? MaxOpenPerUser = 1);

public record TicketsConfigDto(
    bool Enabled,
    string? CategoryId,
    string? SupportRoleId,
    string? LogChannelId,
    int MaxOpenPerUser,
    int NextTicketNumber);

public record ReserveTicketRequest(string AuthorId);

public record CreateTicketRequest(
    int TicketNumber,
    string AuthorId,
    string ChannelId,
    string Topic,
    string? Subject = null);

public record ClaimTicketRequest(string StaffId);

public record CloseTicketRequest(string ClosedById, string? ResolutionNote = null);

public record TicketDto(
    int TicketNumber,
    string GuildId,
    string ChannelId,
    string AuthorId,
    string Topic,
    string? Subject,
    string? ClaimedById,
    string? ClosedById,
    string? ResolutionNote,
    string Status,
    DateTime CreatedAt,
    DateTime? ClosedAt);

public record ImportLevelsRequest(
    string Mode,
    List<ImportLevelItemRequest> Items);

public record ReactionRoleRequest(string GuildId, string Category, string Emoji, string RoleId, string Name);

public record UserDto(string GuildId, string DiscordId, bool IsVerified, DateTime JoinedAt, List<string> Roles);