import { Navigate, Route, Routes } from "react-router-dom";
import Dashboard from "./pages/Dashboard";
import Runner from "./pages/Runner";
import Picker from "./pages/Picker";
import Connect from "./pages/Connect";
import Setup from "./pages/Setup";
import Scan from "./pages/Scan";
import WhatIf from "./pages/WhatIf";

export default function App() {
  return (
    <Routes>
      <Route path="/dashboard" element={<Dashboard />} />
      <Route path="/runner" element={<Runner />} />
      <Route path="/picker" element={<Picker />} />
      <Route path="/scan" element={<Scan />} />
      <Route path="/whatif" element={<WhatIf />} />
      <Route path="/connect" element={<Connect />} />
      <Route path="/setup" element={<Setup />} />
      <Route path="/" element={<Navigate to="/dashboard" replace />} />
      <Route path="*" element={<Navigate to="/dashboard" replace />} />
    </Routes>
  );
}
