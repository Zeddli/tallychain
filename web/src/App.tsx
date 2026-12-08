import { Navigate, Route, Routes } from "react-router-dom";
import Dashboard from "./pages/Dashboard";

export default function App() {
  return (
    <Routes>
      <Route path="/dashboard" element={<Dashboard />} />
      <Route path="/" element={<Navigate to="/dashboard" replace />} />
      {/* /runner, /picker (Task 9), /simulate (Task 9b) are added later */}
      <Route path="*" element={<Navigate to="/dashboard" replace />} />
    </Routes>
  );
}
