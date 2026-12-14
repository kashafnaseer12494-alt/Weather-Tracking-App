import { LEVELS, RULES } from "../constants.js";
import { useUnits } from "../units.jsx";
import { useRouting } from "../routing.jsx";

export default function RulesPanel() {
  const u = useUnits();
  const routing = useRouting();
  return (
    <div className="rules">
      {u.metric && <p className="muted">Rules are evaluated in mph and inches; metric values are rounded conversions.</p>}
      <p className="muted">Each checkpoint gets the worst level of wind, rain and snow, after the load rules below.</p>
      <div className="table-scroll">
        <table>
          <thead>
            <tr><th></th>{LEVELS.map((l) => <th key={l.label}><span className="dot" style={{ background: l.color }} />{l.label}</th>)}</tr>
          </thead>
          <tbody>
            {RULES[u.system].map((r) => (<tr key={r.name}><th scope="row">{r.name}</th>{r.rows.map((c) => <td key={c}>{c}</td>)}</tr>))}
          </tbody>
        </table>
      </div>
      <h3>Load rules</h3>
      <ul>
        <li>Wind {u.speed(55)} or more: No Travel for any load.</li>
        <li>Wind {u.speed(45)}–{u.speed(54)} with cargo over {u.weight(30000)}: No Travel.</li>
        <li>Wind {u.speed(35)}–{u.speed(44)} with cargo over {u.weight(40000)}: Severe.</li>
      </ul>
      <h3>How routes are ranked</h3>
      <ol>
        <li>Fewest Severe-risk distance.</li>
        <li>Fewest High-risk distance.</li>
        <li>Lowest average risk (0 = Low, 4 = No Travel, weighted by distance).</li>
        <li>Shortest travel time.</li>
      </ol>
      <h3>Eligibility</h3>
      <p className="muted">Routes with vehicle-restriction warnings ({routing.truck ? "reported by HERE truck routing" : "the free OSRM router never reports any"}), incomplete weather data or No Travel conditions are never recommended. If no route qualifies, Haulcast shows "No reliable safe recommendation available."</p>
      <h3>When to stay put</h3>
      <p className="muted">If every route reaches No Travel conditions, Haulcast shows a DO NOT DEPART warning instead of a recommendation.</p>
    </div>
  );
}
