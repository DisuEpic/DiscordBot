using DiscordBot_API.Models;
using Microsoft.EntityFrameworkCore;

namespace DiscordBot_API.Data;

public class AppDbContext : DbContext
{
    public AppDbContext(DbContextOptions<AppDbContext> options) : base(options) { }

    public DbSet<User> Users => Set<User>();
    public DbSet<ReactionRole> Reactions => Set<ReactionRole>();

    public DbSet<GuildCoreConfig> GuildCoreConfigs => Set<GuildCoreConfig>();
    public DbSet<GuildSecurityConfig> GuildSecurityConfigs => Set<GuildSecurityConfig>();
    public DbSet<GuildWelcomeConfig> GuildWelcomeConfigs => Set<GuildWelcomeConfig>();
    public DbSet<GuildVoiceConfig> GuildVoiceConfigs => Set<GuildVoiceConfig>();
    public DbSet<GuildAiConfig> GuildAiConfigs => Set<GuildAiConfig>();
    public DbSet<GuildStatsConfig> GuildStatsConfigs => Set<GuildStatsConfig>();
    public DbSet<GuildLevelsConfig> GuildLevelsConfigs => Set<GuildLevelsConfig>();
    public DbSet<UserLevel> UserLevels => Set<UserLevel>();
    public DbSet<GuildTicketsConfig> GuildTicketsConfigs => Set<GuildTicketsConfig>();
    public DbSet<Ticket> Tickets => Set<Ticket>();

    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        base.OnModelCreating(modelBuilder);

        modelBuilder.Entity<User>(e =>
        {
            e.Property(u => u.GuildId).HasMaxLength(32);
            e.Property(u => u.DiscordId).HasMaxLength(32);
            e.HasIndex(u => new { u.GuildId, u.DiscordId }).IsUnique();
        });

        modelBuilder.Entity<ReactionRole>(e =>
        {
            e.Property(r => r.GuildId).HasMaxLength(32);
            e.Property(r => r.RoleId).HasMaxLength(32);
            e.Property(r => r.Category).HasMaxLength(64);
            e.Property(r => r.Emoji).HasMaxLength(64);
            e.Property(r => r.Name).HasMaxLength(100);
            e.HasIndex(r => new { r.GuildId, r.RoleId }).IsUnique();
        });

        modelBuilder.Entity<GuildCoreConfig>(e =>
        {
            e.Property(c => c.GuildId).HasMaxLength(32);
            e.Property(c => c.LogChannelId).HasMaxLength(32);
            e.HasIndex(c => c.GuildId).IsUnique();

            e.HasOne(c => c.Security)
                .WithOne()
                .HasForeignKey<GuildSecurityConfig>(s => s.GuildId)
                .HasPrincipalKey<GuildCoreConfig>(c => c.GuildId)
                .OnDelete(DeleteBehavior.Cascade);

            e.HasOne(c => c.Welcome)
                .WithOne()
                .HasForeignKey<GuildWelcomeConfig>(w => w.GuildId)
                .HasPrincipalKey<GuildCoreConfig>(c => c.GuildId)
                .OnDelete(DeleteBehavior.Cascade);

            e.HasOne(c => c.Voice)
                .WithOne()
                .HasForeignKey<GuildVoiceConfig>(v => v.GuildId)
                .HasPrincipalKey<GuildCoreConfig>(c => c.GuildId)
                .OnDelete(DeleteBehavior.Cascade);

            e.HasOne(c => c.Ai)
                .WithOne()
                .HasForeignKey<GuildAiConfig>(a => a.GuildId)
                .HasPrincipalKey<GuildCoreConfig>(c => c.GuildId)
                .OnDelete(DeleteBehavior.Cascade);
            e.HasOne(c => c.Stats)
                .WithOne()
                .HasForeignKey<GuildStatsConfig>(s => s.GuildId)
                .HasPrincipalKey<GuildCoreConfig>(c => c.GuildId)
                .OnDelete(DeleteBehavior.Cascade);
            e.HasOne(c => c.Levels)
                .WithOne()
                .HasForeignKey<GuildLevelsConfig>(l => l.GuildId)
                .HasPrincipalKey<GuildCoreConfig>(c => c.GuildId)
                .OnDelete(DeleteBehavior.Cascade);
            e.HasOne(c => c.Tickets)
                .WithOne()
                .HasForeignKey<GuildTicketsConfig>(t => t.GuildId)
                .HasPrincipalKey<GuildCoreConfig>(c => c.GuildId)
                .OnDelete(DeleteBehavior.Cascade);
        });

        modelBuilder.Entity<GuildSecurityConfig>(e =>
        {
            e.HasKey(s => s.GuildId);
            e.Property(s => s.GuildId).HasMaxLength(32);
            e.Property(s => s.VerificationRoleId).HasMaxLength(32);
            e.Property(s => s.TrapChannelId).HasMaxLength(32);
        });

        modelBuilder.Entity<GuildWelcomeConfig>(e =>
        {
            e.HasKey(w => w.GuildId);
            e.Property(w => w.GuildId).HasMaxLength(32);
            e.Property(w => w.ChannelId).HasMaxLength(32);
        });

        modelBuilder.Entity<GuildVoiceConfig>(e =>
        {
            e.HasKey(v => v.GuildId);
            e.Property(v => v.GuildId).HasMaxLength(32);
            e.Property(v => v.GeneratorChannelId).HasMaxLength(32);
            e.Property(v => v.RoomTemplate).HasMaxLength(64);
        });

        modelBuilder.Entity<GuildAiConfig>(e =>
        {
            e.HasKey(a => a.GuildId);
            e.Property(a => a.GuildId).HasMaxLength(32);
            e.Property(a => a.Mode).HasMaxLength(32);
            e.Property(a => a.Provider).HasMaxLength(32);
        });
        modelBuilder.Entity<GuildStatsConfig>(e =>
        {
            e.HasKey(s => s.GuildId);
            e.Property(s => s.GuildId).HasMaxLength(32);
            e.Property(s => s.Style).HasMaxLength(16);
            e.Property(s => s.CategoryId).HasMaxLength(32);
            e.Property(s => s.AllMembersChannelId).HasMaxLength(32);
            e.Property(s => s.MembersChannelId).HasMaxLength(32);
            e.Property(s => s.BotsChannelId).HasMaxLength(32);
            e.Property(s => s.ChannelsChannelId).HasMaxLength(32);
            e.Property(s => s.RolesChannelId).HasMaxLength(32);
            e.Property(s => s.VoiceChannelId).HasMaxLength(32);
        });
        modelBuilder.Entity<GuildLevelsConfig>(e =>
        {
            e.HasKey(l => l.GuildId);
            e.Property(l => l.GuildId).HasMaxLength(32);
            e.Property(l => l.AnnounceChannelId).HasMaxLength(32);
        });

        modelBuilder.Entity<UserLevel>(e =>
        {
            e.Property(u => u.GuildId).HasMaxLength(32);
            e.Property(u => u.DiscordId).HasMaxLength(32);
            e.HasIndex(u => new { u.GuildId, u.DiscordId }).IsUnique();
            e.HasIndex(u => new { u.GuildId, u.TotalXp });
        });
        modelBuilder.Entity<GuildTicketsConfig>(e =>
        {
            e.HasKey(t => t.GuildId);
            e.Property(t => t.GuildId).HasMaxLength(32);
            e.Property(t => t.CategoryId).HasMaxLength(32);
            e.Property(t => t.SupportRoleId).HasMaxLength(32);
            e.Property(t => t.LogChannelId).HasMaxLength(32);
        });

        modelBuilder.Entity<Ticket>(e =>
        {
            e.Property(t => t.GuildId).HasMaxLength(32);
            e.Property(t => t.ChannelId).HasMaxLength(32);
            e.Property(t => t.AuthorId).HasMaxLength(32);
            e.Property(t => t.Topic).HasMaxLength(32);
            e.Property(t => t.Subject).HasMaxLength(500);
            e.Property(t => t.ClaimedById).HasMaxLength(32);
            e.Property(t => t.ClosedById).HasMaxLength(32);
            e.Property(t => t.ResolutionNote).HasMaxLength(1000);
            e.Property(t => t.Status).HasMaxLength(16);

            e.HasIndex(t => t.ChannelId).IsUnique();
            e.HasIndex(t => new { t.GuildId, t.TicketNumber }).IsUnique();
            e.HasIndex(t => new { t.GuildId, t.AuthorId, t.Status });
        });
    }
}