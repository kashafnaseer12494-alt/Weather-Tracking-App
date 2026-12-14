import { useEffect, useRef } from "react";
import { useMap } from "react-leaflet";
import L from "../leafletGlobal.js";
import "leaflet.heat";

const GRADIENT = { 0.15: "#2e9d6b", 0.38: "#d9a514", 0.62: "#ea7317", 0.82: "#d0343c", 1.0: "#6a1b6e" };

// points: [[lat, lon, intensity 0..1], ...]. The layer object is created once and only its data changes,
// which keeps the 0-48h slider smooth.
export default function HeatLayer({ points }) {
  const map = useMap();
  const layerRef = useRef(null);

  useEffect(() => {
    const layer = L.heatLayer([], { radius: 34, blur: 28, maxZoom: 8, max: 1, minOpacity: 0.3, gradient: GRADIENT });
    layer.addTo(map);
    layerRef.current = layer;
    return () => { layer.remove(); layerRef.current = null; };
  }, [map]);

  useEffect(() => { layerRef.current?.setLatLngs(points); }, [points]);
  return null;
}
