// Order matches the backend: index = risk level number.
export const LEVELS = [
  { label: "Low", color: "#2e9d6b" },
  { label: "Moderate", color: "#d9a514" },
  { label: "High", color: "#ea7317" },
  { label: "Severe", color: "#d0343c" },
  { label: "No Travel", color: "#6a1b6e" },
];
// Missing forecast data. It is never drawn as Low/green.
export const UNKNOWN = { label: "Unknown", color: "#8a97a0" };
export const UNKNOWN_COLOR = UNKNOWN.color;
export const FORECAST_HOURS = 48;

/** Colour/label for a level that may be null (= unknown). */
export const levelInfo = (lvl) => (lvl === null || lvl === undefined ? UNKNOWN : LEVELS[lvl]);

// The rules are evaluated in mph, in/hr (rain) and in/hr of snowfall depth. Metric rows are rounded display conversions.
export const RULES = {
  imperial: [
    { name: "Wind (mph)", rows: ["< 25", "25–34", "35–44", "45–54", "≥ 55"] },
    { name: "Rain (in/hr)", rows: ["< 0.10", "0.10–0.25", "0.25–0.50", "0.50–1.00", "> 1.00"] },
    { name: "Snow (in/hr)", rows: ["< 0.5", "0.5–1.0", "1.0–2.0", "2.0–3.0", "> 3.0"] },
  ],
  metric: [
    { name: "Wind (km/h) ≈", rows: ["< 40", "40–56", "56–72", "72–88", "≥ 89"] },
    { name: "Rain (mm/h) ≈", rows: ["< 2.5", "2.5–6.4", "6.4–12.7", "12.7–25.4", "> 25.4"] },
    { name: "Snow (cm/h) ≈", rows: ["< 1.3", "1.3–2.5", "2.5–5.1", "5.1–7.6", "> 7.6"] },
  ],
};

export const DEFAULT_VEHICLE = {
  type: "tractor",
  cargo_weight_lb: "42000",
  gross_weight_lb: "80000",
  height_ft: "13.5",
  width_ft: "8.5",
  length_ft: "70",
  axle_count: "5",
  weight_per_axle_lb: "",
  trailer_count: "1",
};
