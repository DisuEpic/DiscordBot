using DiscordBot_API.Data;
using DiscordBot_API.DTO;
using DiscordBot_API.Helpers;
using DiscordBot_API.Models;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace DiscordBot_API.Controllers;

[ApiController]
[Route("api/[controller]")]
public class TicketsController : ControllerBase
{
    private readonly AppDbContext _context;

    public TicketsController(AppDbContext context) => _context = context;

    private static TicketDto ToDto(Ticket t) => new(
        t.TicketNumber,
        t.GuildId,
        t.ChannelId,
        t.AuthorId,
        t.Topic,
        t.Subject,
        t.ClaimedById,
        t.ClosedById,
        t.ResolutionNote,
        t.Status,
        t.CreatedAt,
        t.ClosedAt);

    private static string TrimToMax(string? value, int maxLen)
    {
        var trimmed = (value ?? string.Empty).Trim();
        return trimmed.Length <= maxLen ? trimmed : trimmed[..maxLen];
    }

    [HttpPost("{guildId}/reserve")]
    public async Task<IActionResult> ReserveTicket(string guildId, [FromBody] ReserveTicketRequest request)
    {
        if (!Snowflake.IsValid(guildId) || !Snowflake.IsValid(request.AuthorId))
            return BadRequest(new { message = "Некорректный GuildId или AuthorId." });

        await using var tx = await _context.Database.BeginTransactionAsync();

        var cfg = await _context.GuildTicketsConfigs
            .FirstOrDefaultAsync(t => t.GuildId == guildId);

        if (cfg == null || !cfg.Enabled)
            return BadRequest(new { message = "Система тикетов на этом сервере не настроена или отключена." });

        var openCount = await _context.Tickets.CountAsync(t =>
            t.GuildId == guildId &&
            t.AuthorId == request.AuthorId &&
            t.Status != "closed");

        if (openCount >= cfg.MaxOpenPerUser)
            return Conflict(new { message = $"У вас уже открыт максимум тикетов ({cfg.MaxOpenPerUser})." });

        var ticketNumber = cfg.NextTicketNumber;
        cfg.NextTicketNumber = ticketNumber + 1;

        await _context.SaveChangesAsync();
        await tx.CommitAsync();

        return Ok(new { ticketNumber });
    }

    [HttpPost("{guildId}")]
    public async Task<IActionResult> CreateTicket(string guildId, [FromBody] CreateTicketRequest request)
    {
        if (!Snowflake.IsValid(guildId) ||
            !Snowflake.IsValid(request.AuthorId) ||
            !Snowflake.IsValid(request.ChannelId))
        {
            return BadRequest(new { message = "Некорректный формат Snowflake ID." });
        }

        if (request.TicketNumber <= 0)
            return BadRequest(new { message = "Некорректный номер тикета." });

        var topic = TrimToMax(request.Topic, 32).ToLowerInvariant();
        if (string.IsNullOrEmpty(topic))
            topic = "other";

        var subject = string.IsNullOrWhiteSpace(request.Subject)
            ? null
            : TrimToMax(request.Subject, 500);

        var ticket = new Ticket
        {
            GuildId = guildId,
            TicketNumber = request.TicketNumber,
            ChannelId = request.ChannelId,
            AuthorId = request.AuthorId,
            Topic = topic,
            Subject = subject,
            Status = "open",
            CreatedAt = DateTime.UtcNow
        };

        _context.Tickets.Add(ticket);
        await _context.SaveChangesAsync();
        return Ok(ToDto(ticket));
    }

    [HttpGet("by-channel/{channelId}")]
    public async Task<IActionResult> GetByChannel(string channelId)
    {
        if (!Snowflake.IsValid(channelId))
            return BadRequest(new { message = "Некорректный ChannelId." });

        var ticket = await _context.Tickets
            .AsNoTracking()
            .FirstOrDefaultAsync(t => t.ChannelId == channelId);

        return ticket == null
            ? NotFound(new { message = "Тикет для этого канала не найден." })
            : Ok(ToDto(ticket));
    }

    [HttpPost("by-channel/{channelId}/claim")]
    public async Task<IActionResult> ClaimTicket(string channelId, [FromBody] ClaimTicketRequest request)
    {
        if (!Snowflake.IsValid(channelId) || !Snowflake.IsValid(request.StaffId))
            return BadRequest(new { message = "Некорректный ChannelId или StaffId." });

        var ticket = await _context.Tickets.FirstOrDefaultAsync(t => t.ChannelId == channelId);
        if (ticket == null)
            return NotFound(new { message = "Тикет не найден." });

        if (ticket.Status == "closed")
            return Conflict(new { message = "Тикет уже закрыт." });

        if (ticket.Status == "claimed" && ticket.ClaimedById != null)
            return Conflict(new { message = $"Тикет уже взят в работу (<@{ticket.ClaimedById}>)." });

        ticket.ClaimedById = request.StaffId;
        ticket.Status = "claimed";
        await _context.SaveChangesAsync();

        return Ok(ToDto(ticket));
    }

    [HttpPost("by-channel/{channelId}/close")]
    public async Task<IActionResult> CloseTicket(string channelId, [FromBody] CloseTicketRequest request)
    {
        if (!Snowflake.IsValid(channelId) || !Snowflake.IsValid(request.ClosedById))
            return BadRequest(new { message = "Некорректный ChannelId или ClosedById." });

        var ticket = await _context.Tickets.FirstOrDefaultAsync(t => t.ChannelId == channelId);
        if (ticket == null)
            return NotFound(new { message = "Тикет не найден." });

        if (ticket.Status == "closed")
            return Conflict(new { message = "Тикет уже закрыт." });

        ticket.ClosedById = request.ClosedById;
        ticket.ResolutionNote = string.IsNullOrWhiteSpace(request.ResolutionNote)
            ? null
            : TrimToMax(request.ResolutionNote, 1000);
        ticket.Status = "closed";
        ticket.ClosedAt = DateTime.UtcNow;

        await _context.SaveChangesAsync();
        return Ok(ToDto(ticket));
    }
}