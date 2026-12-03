import { BrowserRouter, Route, Routes } from "react-router";
import { Layout } from "@/app/Layout";
import { Placeholder } from "@/app/Placeholder";
import { StatusPage } from "@/features/status/StatusPage";

export function AppRouter() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<StatusPage />} />
          <Route path="szenen" element={<Placeholder title="Szenen" />} />
          <Route path="kamera" element={<Placeholder title="Kamera" />} />
          <Route path="system" element={<Placeholder title="System" />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
