import { BrowserRouter, Route, Routes } from "react-router";
import { Layout } from "@/app/Layout";
import { Placeholder } from "@/app/Placeholder";
import { SceneDetailPage } from "@/features/scenes/SceneDetailPage";
import { ScenesPage } from "@/features/scenes/ScenesPage";
import { StatusPage } from "@/features/status/StatusPage";

export function AppRouter() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<StatusPage />} />
          <Route path="szenen" element={<ScenesPage />} />
          <Route path="szenen/:id" element={<SceneDetailPage />} />
          <Route path="kamera" element={<Placeholder title="Kamera" />} />
          <Route path="system" element={<Placeholder title="System" />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
