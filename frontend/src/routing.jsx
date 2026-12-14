import { createContext, useContext } from "react";

// What the backend's routing provider can do. Filled from /api/health/ (no secrets). Until it loads we assume the
// cautious case (car routes, no truck checks), so the UI never claims a check that is not happening.
export const RoutingContext = createContext({ provider: "osrm", truck: false });
export const useRouting = () => useContext(RoutingContext);
