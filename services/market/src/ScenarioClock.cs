using Ballast.Contracts.Sim.V1;

namespace Ballast.Market;

/// <summary>Scenario time as <c>sim.clock.v1</c> tells it. Wall time comes from the <see cref="TimeProvider"/>, the only clock here.</summary>
internal sealed class ScenarioClock(TimeProvider wall)
{
    private ClockAnchor? _anchor;

    public void Follow(ClockAnchor anchor)
    {
        if (anchor.AnchorWall is not null && (_anchor is null || anchor.Revision > _anchor.Revision))
        {
            _anchor = anchor;
        }
    }

    /// <summary>Null until the first anchor is here.</summary>
    public long? NowUs => _anchor is null
        ? null
        : _anchor.AnchorScenarioUs + (long)((Int128)WallUsSince(_anchor) * _anchor.SpeedMilli / 1000);

    private long WallUsSince(ClockAnchor anchor) =>
        (wall.GetUtcNow() - anchor.AnchorWall.ToDateTimeOffset()).Ticks / TimeSpan.TicksPerMicrosecond;
}
