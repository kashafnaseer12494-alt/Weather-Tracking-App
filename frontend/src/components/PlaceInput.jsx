import { useEffect, useRef, useState } from "react";
import { searchPlaces } from "../api.js";

export default function PlaceInput({ id, label, value, onChange, error }) {
  const [text, setText] = useState(value?.label || "");
  const [options, setOptions] = useState([]);
  const [state, setState] = useState("idle"); // idle | loading | empty | error
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [errMsg, setErrMsg] = useState("");
  const abortRef = useRef(null);
  const timerRef = useRef(null);

  useEffect(() => () => { clearTimeout(timerRef.current); abortRef.current?.abort(); }, []);

  function handleInput(e) {
    const q = e.target.value;
    setText(q);
    onChange(null); // typing again clears the confirmed place
    clearTimeout(timerRef.current);
    abortRef.current?.abort();
    if (q.trim().length < 3) { setOptions([]); setState("idle"); setOpen(false); return; }
    setState("loading"); setOpen(true);
    timerRef.current = setTimeout(async () => {  // wait for typing to pause (keeps the number of search requests low)
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      try {
        const { results } = await searchPlaces(q.trim(), ctrl.signal);
        setOptions(results); setActive(-1); setState(results.length ? "idle" : "empty");
      } catch (err) {
        if (err.name !== "AbortError") { setErrMsg(err.status === 429 ? "Too many searches. Wait a few seconds." : "Search is unavailable. Wait a moment and retype."); setState("error"); }
      }
    }, 450);
  }

  function choose(place) {
    setText(place.label); onChange(place); setOpen(false); setOptions([]);
  }

  function onKeyDown(e) {
    if (!open || !options.length) return;
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => (a + 1) % options.length); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => (a <= 0 ? options.length - 1 : a - 1)); }
    else if (e.key === "Enter" && active >= 0) { e.preventDefault(); choose(options[active]); }
    else if (e.key === "Escape") setOpen(false);
  }

  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="place">
        <input id={id} type="text" autoComplete="off" role="combobox" aria-expanded={open} aria-controls={`${id}-list`}
          value={text} onChange={handleInput} onKeyDown={onKeyDown} onFocus={() => options.length && setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)} placeholder="City, address or ZIP"
          aria-invalid={!!error} className={value ? "confirmed" : ""} />
        {value && <span className="tick" aria-label="Place confirmed">✓</span>}
        {open && (
          <ul id={`${id}-list`} role="listbox" className="suggestions">
            {state === "loading" && <li className="hint">Searching…</li>}
            {state === "empty" && <li className="hint">No match. Try a nearby city or add the state.</li>}
            {state === "error" && <li className="hint">{errMsg}</li>}
            {options.map((o, i) => (
              <li key={`${o.lat},${o.lon}`} role="option" aria-selected={i === active}
                className={i === active ? "active" : ""} onMouseDown={() => choose(o)}>{o.label}</li>
            ))}
          </ul>
        )}
      </div>
      {error && <p className="field-error">{error}</p>}
    </div>
  );
}
