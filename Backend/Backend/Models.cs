using System.ComponentModel.DataAnnotations.Schema;

namespace DiscordBot_API.Models;

public class User
{
    public Guid Id { get; set; } = Guid.NewGuid();
    public required string GuildId { get; set; }
    public required string DiscordId { get; set; }
    public bool IsVerified { get; set; } = false;
    public DateTime JoinedAt { get; set; } = DateTime.UtcNow;
    public List<string> Roles { get; set; } = new();   // ID ролей
}


public class GuildCoreConfig
{
    public Guid Id { get; set; } = Guid.NewGuid();
    public required string GuildId { get; set; }
    public string? LogChannelId { get; set; }
    public bool IsPremium { get; set; } = false;
    public DateTime? PremiumUntil { get; set; }

    public GuildSecurityConfig? Security { get; set; }
    public GuildWelcomeConfig? Welcome { get; set; }
    public GuildVoiceConfig? Voice { get; set; }
    public GuildAiConfig? Ai { get; set; }
    public GuildStatsConfig? Stats { get; set; }
    public GuildLevelsConfig? Levels { get; set; }
    public GuildTicketsConfig? Tickets { get; set; }
}

public class GuildSecurityConfig
{
    public required string GuildId { get; set; }
    public string? VerificationRoleId { get; set; }
    public string? TrapChannelId { get; set; }
    public bool UseCaptcha { get; set; } = true;
    public bool AutoKickUnverified { get; set; } = false;
    public int VerifyTimeoutMinutes { get; set; } = 10;
    public bool? AutomodInvites { get; set; }
    public bool? AutomodSpam { get; set; }
    public bool? AutomodMentions { get; set; }
    public string? AutomodInvitesScope { get; set; }
    public string? AutomodSpamScope { get; set; }
    public string? AutomodMentionsScope { get; set; }
}

public class GuildWelcomeConfig
{
    public required string GuildId { get; set; }
    public string? ChannelId { get; set; }
    public string? Title { get; set; }
    public string? Description { get; set; }
}

public class GuildVoiceConfig
{
    public required string GuildId { get; set; }
    public string? GeneratorChannelId { get; set; }
    public string? RoomTemplate { get; set; }
}

public class GuildAiConfig
{
    public required string GuildId { get; set; }
    public bool Enabled { get; set; } = true;
    public string Mode { get; set; } = "standard";
    public string Provider { get; set; } = "auto";
    public int AutoReplyChance { get; set; } = 0;
    public string? CustomScenario { get; set; }
    public string? CustomRules { get; set; }
}
public class GuildStatsConfig
{
    public required string GuildId { get; set; }
    public bool Enabled { get; set; } = false;
    public string Style { get; set; } = "en";

    public string? CategoryId { get; set; }
    public string? AllMembersChannelId { get; set; }
    public string? MembersChannelId { get; set; }
    public string? BotsChannelId { get; set; }
    public string? ChannelsChannelId { get; set; }
    public string? RolesChannelId { get; set; }
    public string? VoiceChannelId { get; set; }
}

[Table("Reactions")]
public class ReactionRole
{
    public Guid Id { get; set; } = Guid.NewGuid();
    public required string GuildId { get; set; }
    public string Category { get; set; } = "Общие";
    public required string Emoji { get; set; }
    public required string RoleId { get; set; }
    public required string Name { get; set; }
}
public class GuildLevelsConfig
{
    public required string GuildId { get; set; }
    public bool Enabled { get; set; } = false;
    public int XpMin { get; set; } = 15;
    public int XpMax { get; set; } = 25;
    public int CooldownSeconds { get; set; } = 60;
    public int VoiceXpPerMinute { get; set; } = 5;
    public string? AnnounceChannelId { get; set; }
    public string? IgnoredChannelIdsJson { get; set; }
    public string? RoleRewardsJson { get; set; }
}

public class UserLevel
{
    public Guid Id { get; set; } = Guid.NewGuid();
    public required string GuildId { get; set; }
    public required string DiscordId { get; set; }
    public long TotalXp { get; set; } = 0;
    public int Level { get; set; } = 0;
    public int Messages { get; set; } = 0;
    public int VoiceMinutes { get; set; } = 0;
    public DateTime UpdatedAt { get; set; } = DateTime.UtcNow;
}

public class GuildTicketsConfig
{
    public required string GuildId { get; set; }
    public bool Enabled { get; set; } = false;
    public string? CategoryId { get; set; }
    public string? SupportRoleId { get; set; }
    public string? LogChannelId { get; set; }
    public int MaxOpenPerUser { get; set; } = 1;
    public int NextTicketNumber { get; set; } = 1;
}

public class Ticket
{
    public Guid Id { get; set; } = Guid.NewGuid();
    public required string GuildId { get; set; }
    public int TicketNumber { get; set; }
    public required string ChannelId { get; set; }
    public required string AuthorId { get; set; }
    public string Topic { get; set; } = "other";
    public string? Subject { get; set; }
    public string? ClaimedById { get; set; }
    public string? ClosedById { get; set; }
    public string? ResolutionNote { get; set; }
    public string Status { get; set; } = "open";
    public DateTime CreatedAt { get; set; } = DateTime.UtcNow;
    public DateTime? ClosedAt { get; set; }
}