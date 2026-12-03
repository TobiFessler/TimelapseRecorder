// Stands in for the pages of steps 5.6 (Szenen) and 5.7 (Kamera, System).
export function Placeholder({ title }: { title: string }) {
  return (
    <section className="space-y-2 py-4">
      <h2 className="font-heading text-lg">{title}</h2>
      <p className="text-muted-foreground">Diese Seite kommt bald.</p>
    </section>
  );
}
