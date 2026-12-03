import { BrowserRouter, Route, Routes } from "react-router";
import { Layout } from "@/app/Layout";
import { CameraPage } from "@/features/camera/CameraPage";
import { SceneDetailPage } from "@/features/scenes/SceneDetailPage";
import { ScenesPage } from "@/features/scenes/ScenesPage";
import { StatusPage } from "@/features/status/StatusPage";
import { SystemPage } from "@/features/system/SystemPage";

export function AppRouter() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<StatusPage />} />
          <Route path="szenen" element={<ScenesPage />} />
          <Route path="szenen/:id" element={<SceneDetailPage />} />
          <Route path="kamera" element={<CameraPage />} />
          <Route path="system" element={<SystemPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
