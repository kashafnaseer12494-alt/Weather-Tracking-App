export default function DoNotDepart({ recommendation }) {
  return (
    <div className="dnd" role="alert">
      <div className="dnd-icon" aria-hidden="true">⛔</div>
      <div>
        <h2>DO NOT DEPART</h2>
        <p><b>Every available route has No Travel weather conditions</b> for this vehicle and departure time.</p>
        <p className="dnd-sub">{recommendation.reasons[recommendation.reasons.length - 1]}</p>
      </div>
    </div>
  );
}
