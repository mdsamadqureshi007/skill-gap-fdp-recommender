export function AboutPage() {
  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-bold text-slate-900">
          About Skill Gap &amp; FDP Recommender
        </h2>
        <p className="text-sm text-slate-600">
          Academic project architecture, transparent RAG workflow, and responsible framing.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-2">
          <h3 className="text-base font-semibold text-slate-900">
            1. Hybrid RAG Architecture
          </h3>
          <ol className="list-decimal pl-5 text-sm text-slate-600 space-y-1.5">
            <li>
              <strong>SQLite3 Source of Truth:</strong> Stores normalized faculty profiles, subjects, research interests, FDP catalogue, and attendance history.
            </li>
            <li>
              <strong>Rule-Based Coverage Analysis:</strong> Deterministic Python logic classifies categories into directly relevant, partially relevant, and unrelated without relying on an LLM.
            </li>
            <li>
              <strong>Hugging Face Embeddings:</strong> <code>sentence-transformers/all-MiniLM-L6-v2</code> converts FDP descriptions and faculty query profiles into 384-dimensional vectors.
            </li>
            <li>
              <strong>ChromaDB Vector Store:</strong> Persistent cosine similarity search retrieves relevant catalogue FDPs without duplicate vectors.
            </li>
            <li>
              <strong>Groq Cloud Validation Gate:</strong> Groq explains why retrieved FDPs fit; the backend rejects any unverified IDs and falls back deterministically if Groq is unavailable.
            </li>
          </ol>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-3">
          <h3 className="text-base font-semibold text-slate-900">
            2. Ethical Framing &amp; Demo Limitations
          </h3>
          <p className="text-sm text-slate-600">
            Not attending a Faculty Development Program does <strong>not</strong>{' '}
            imply that a faculty member lacks subject competence. Outputs are framed strictly as{' '}
            <strong>potential FDP coverage gaps</strong> based on recorded training logs.
          </p>
          <p className="text-sm text-slate-600">
            All default faculty profiles, FDP offerings, and attendance entries seeded in this demonstration are{' '}
            <strong>synthetic demonstration data</strong> created solely for academic project evaluation.
          </p>
          <p className="text-sm text-slate-600">
            API secrets such as <code>GROQ_API_KEY</code> remain strictly in backend environment variables and are never exposed to the browser.
          </p>
        </section>
      </div>
    </div>
  );
}
