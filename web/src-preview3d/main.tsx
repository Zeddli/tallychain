/**
 * Standalone 3D preview page for the Hunyuan3D prop models.
 *
 * NOT part of the dashboard: it is its own HTML entry (web/preview3d.html)
 * importing from this separate folder (web/src-preview3d/), so nothing in
 * web/src or the live app is touched. It reads the manifest that
 * tools/hunyuan3d/generate.py writes to /models3d/index.json and shows each
 * model in its own orbitable canvas next to a plain reference box.
 */
import { Suspense, StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Canvas } from "@react-three/fiber";
import { Grid, OrbitControls, useGLTF } from "@react-three/drei";

type ModelInfo = {
  name: string;
  model_file: string;
  file_size_bytes?: number;
};

type Manifest = { models: ModelInfo[] };

function fmtBytes(n?: number): string {
  if (!n) return "unknown size";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

function GltfModel({ url }: { url: string }) {
  const { scene } = useGLTF(url);
  return <primitive object={scene} />;
}

function SceneLights() {
  return (
    <>
      <ambientLight intensity={0.7} />
      <directionalLight position={[3, 5, 2]} intensity={1.4} />
      <Grid
        args={[10, 10]}
        cellSize={0.25}
        cellThickness={0.6}
        sectionSize={1}
        sectionThickness={1}
        cellColor="#4a5568"
        sectionColor="#64748b"
        fadeDistance={20}
        infiniteGrid
      />
    </>
  );
}

function ModelCard({ m }: { m: ModelInfo }) {
  return (
    <section className="card">
      <h2>{m.name}</h2>
      <div className="canvases">
        <figure>
          <Canvas camera={{ position: [1.6, 1.2, 1.6], fov: 50 }}>
            <color attach="background" args={["#222a36"]} />
            <SceneLights />
            <Suspense fallback={null}>
              <GltfModel url={`/models3d/${m.model_file}`} />
            </Suspense>
            <OrbitControls makeDefault />
          </Canvas>
          <figcaption>generated model (drag to orbit)</figcaption>
        </figure>
        <figure>
          <Canvas camera={{ position: [1.6, 1.2, 1.6], fov: 50 }}>
            <color attach="background" args={["#222a36"]} />
            <SceneLights />
            <mesh position={[0, 0.25, 0]}>
              <boxGeometry args={[0.5, 0.5, 0.5]} />
              <meshStandardMaterial color="#c8ccd2" />
            </mesh>
            <OrbitControls makeDefault />
          </Canvas>
          <figcaption>0.5 m reference box</figcaption>
        </figure>
      </div>
      <p className="meta">
        {m.model_file} &middot; {fmtBytes(m.file_size_bytes)}
      </p>
    </section>
  );
}

function App() {
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/models3d/index.json")
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json() as Promise<Manifest>;
      })
      .then(setManifest)
      .catch(() =>
        setError(
          "No models yet. web/public/models3d/index.json was not found.\n" +
            "Generate models first:\n" +
            "  .venv3d/bin/python -m tools.hunyuan3d.prepare\n" +
            "  .venv3d/bin/python -m tools.hunyuan3d.generate",
        ),
      );
  }, []);

  if (error) return <div className="empty">{error}</div>;
  if (!manifest) return <div className="empty">Loading manifest...</div>;
  if (manifest.models.length === 0)
    return <div className="empty">Manifest is empty - no models generated yet.</div>;

  return (
    <main>
      {manifest.models.map((m) => (
        <ModelCard key={m.name} m={m} />
      ))}
    </main>
  );
}

const rootEl = document.getElementById("root");
if (rootEl) {
  createRoot(rootEl).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}
