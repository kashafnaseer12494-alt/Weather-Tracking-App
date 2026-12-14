import { useEffect, useState } from "react";
import { FORECAST_HOURS, levelInfo } from "../constants.js";
import { fmtTime } from "../format.js";

// The track is painted with the worst risk anywhere on the trip corridor for every forecast hour,
// so you can see at a glance when the weather is bad before touching the slider.
export default function ForecastSlider({ hour, onHour, departure, hourWorst, showHeat, onToggleHeat }) {
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => onHour((h) => (h >= FORECAST_HOURS ? 0 : h + 1)), 700);
    return () => clearInterval(t);
  }, [playing, onHour]);

  // hourWorst[h] = { level: worst known level or null, unknown: number of checkpoints without data }
  const stops = hourWorst.map((hw, h) => {
    const color = hw.level === null ? "#c9d2d4" : levelInfo(hw.level).color;
    const a = (h / (FORECAST_HOURS + 1)) * 100, b = ((h + 1) / (FORECAST_HOURS + 1)) * 100;
    return `${color} ${a}% ${b}%`;
  }).join(",");
  const when = new Date(new Date(departure).getTime() + hour * 3600e3).toISOString();
  const worst = hourWorst[hour];

  return (
    <div className="slider-panel">
      <div className="slider-top">
        <label className="toggle">
          <input type="checkbox" checked={showHeat} onChange={onToggleHeat} /> Weather heatmap
        </label>
        <span className="slider-when">{fmtTime(when)} <small>({hour === 0 ? "departure" : `+${hour} h`})</small></span>
        <span className="slider-worst">
          Worst on corridor:{" "}
          {worst.level === null ? <b>no data</b> : <b style={{ color: levelInfo(worst.level).color }}>{levelInfo(worst.level).label}</b>}
          {worst.unknown > 0 && <span className="unk"> · {worst.unknown} checkpoint{worst.unknown > 1 ? "s" : ""} without data</span>}
        </span>
      </div>
      <div className="slider-row">
        <button type="button" className="play" onClick={() => setPlaying((p) => !p)} aria-label={playing ? "Pause forecast" : "Play forecast"}>
          {playing ? "❚❚" : "▶"}
        </button>
        <div className="track-wrap">
          <div className="track" style={{ background: `linear-gradient(90deg, ${stops})` }} aria-hidden="true" />
          <input type="range" min="0" max={FORECAST_HOURS} step="1" value={hour} onChange={(e) => { setPlaying(false); onHour(Number(e.target.value)); }}
            aria-label="Forecast hours after departure" aria-valuetext={`${hour} hours after departure`} />
        </div>
      </div>
      <div className="ticks" aria-hidden="true"><span>0 h</span><span>12 h</span><span>24 h</span><span>36 h</span><span>48 h</span></div>
    </div>
  );
}
