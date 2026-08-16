import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import Operations from "./pages/Operations";
import Intelligence from "./pages/Intelligence";
import OpsSlo from "./pages/OpsSlo";
import ControlRoom from "./pages/ControlRoom";

export default function App() {
  const loc = useLocation();
  const demo = loc.pathname === "/";
  return (
    <>
      {!demo ? (
        <nav>
          <NavLink to="/" end>
            Control Room
          </NavLink>
          <NavLink to="/farm">Operations</NavLink>
          <NavLink to="/intelligence">Intelligence</NavLink>
          <NavLink to="/ops-slo">Ops/SLO</NavLink>
        </nav>
      ) : null}
      <Routes>
        <Route path="/" element={<ControlRoom />} />
        <Route path="/farm" element={<Operations />} />
        <Route path="/intelligence" element={<Intelligence />} />
        <Route path="/ops-slo" element={<OpsSlo />} />
      </Routes>
    </>
  );
}
