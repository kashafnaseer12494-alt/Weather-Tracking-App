import React from "react";
import { createRoot } from "react-dom/client";
import "leaflet/dist/leaflet.css";
import "./styles.css";
import App from "./App.jsx";
import { UnitsProvider } from "./units.jsx";

createRoot(document.getElementById("root")).render(<UnitsProvider><App /></UnitsProvider>);
