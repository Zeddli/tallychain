import { Navigate, Route, Routes } from "react-router-dom";
import Dashboard from "./pages/Dashboard";
import Runner from "./pages/Runner";
import Picker from "./pages/Picker";
import Connect from "./pages/Connect";
import Setup from "./pages/Setup";
import Scan from "./pages/Scan";

export default function App() {
  return (
    <Routes>
      <Route path="/dashboard" element={<Dashboard />} />
      <Route path="/runner" element={<Runner />} />
      <Route path="/picker" element={<Picker />} />
      <Route path="/scan" element={<Scan />} />
      <Route path="/connect" element={<Connect />} />
      <Route path="/setup" element={<Setup />} />
      <Route path="/" element={<Navigate to="/dashboard" replace />} />
      {/* /whatif (Task 9b) is added later */}
      <Route path="*" element={<Navigate to="/dashboard" replace />} />
    </Routes>
  );
}
