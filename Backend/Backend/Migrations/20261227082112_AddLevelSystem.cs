using System;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace DiscordBot_API.Migrations
{
    /// <inheritdoc />
    public partial class AddLevelSystem : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.CreateTable(
                name: "GuildLevelsConfigs",
                columns: table => new
                {
                    GuildId = table.Column<string>(type: "character varying(32)", maxLength: 32, nullable: false),
                    Enabled = table.Column<bool>(type: "boolean", nullable: false),
                    XpMin = table.Column<int>(type: "integer", nullable: false),
                    XpMax = table.Column<int>(type: "integer", nullable: false),
                    CooldownSeconds = table.Column<int>(type: "integer", nullable: false),
                    VoiceXpPerMinute = table.Column<int>(type: "integer", nullable: false),
                    AnnounceChannelId = table.Column<string>(type: "character varying(32)", maxLength: 32, nullable: true),
                    IgnoredChannelIdsJson = table.Column<string>(type: "text", nullable: true),
                    RoleRewardsJson = table.Column<string>(type: "text", nullable: true)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_GuildLevelsConfigs", x => x.GuildId);
                    table.ForeignKey(
                        name: "FK_GuildLevelsConfigs_GuildCoreConfigs_GuildId",
                        column: x => x.GuildId,
                        principalTable: "GuildCoreConfigs",
                        principalColumn: "GuildId",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateTable(
                name: "UserLevels",
                columns: table => new
                {
                    Id = table.Column<Guid>(type: "uuid", nullable: false),
                    GuildId = table.Column<string>(type: "character varying(32)", maxLength: 32, nullable: false),
                    DiscordId = table.Column<string>(type: "character varying(32)", maxLength: 32, nullable: false),
                    TotalXp = table.Column<long>(type: "bigint", nullable: false),
                    Level = table.Column<int>(type: "integer", nullable: false),
                    Messages = table.Column<int>(type: "integer", nullable: false),
                    VoiceMinutes = table.Column<int>(type: "integer", nullable: false),
                    UpdatedAt = table.Column<DateTime>(type: "timestamp with time zone", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_UserLevels", x => x.Id);
                });

            migrationBuilder.CreateIndex(
                name: "IX_UserLevels_GuildId_DiscordId",
                table: "UserLevels",
                columns: new[] { "GuildId", "DiscordId" },
                unique: true);

            migrationBuilder.CreateIndex(
                name: "IX_UserLevels_GuildId_TotalXp",
                table: "UserLevels",
                columns: new[] { "GuildId", "TotalXp" });
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropTable(
                name: "GuildLevelsConfigs");

            migrationBuilder.DropTable(
                name: "UserLevels");
        }
    }
}
