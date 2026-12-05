import Image from "next/image";
import Link from "next/link";

const capabilities = [
  {
    code: "01",
    title: "Spot weak entry sides instantly",
    description:
      "Every Air Defense, Inferno, Scattershot, and Monolith is plotted on a zoom-proof 44×44 isometric grid.",
  },
  {
    code: "02",
    title: "Plans tested against your levels",
    description:
      "10 meta comps and custom armies are audited for housing limits, Freeze coverage, and rules like 'no air'.",
  },
  {
    code: "03",
    title: "Live callouts & Android overlay",
    description:
      "Follow timed troop drops and spell targets on a 3-minute clock—on desktop or over Clash of Clans via APK.",
  },
];

const pipelineNodes = [
  {
    step: "01",
    agent: "Scout",
    role: "Reads base screenshot or JSON onto a 44×44 threat map.",
  },
  {
    step: "02",
    agent: "Tactician",
    role: "Ranks armies with itemized P(1★), P(2★), and P(3★) odds.",
  },
  {
    step: "03",
    agent: "Critic",
    role: "Rejects rule conflicts, kill-zone gaps, and past failures.",
    loop: "Revises up to 3×",
  },
  {
    step: "04",
    agent: "Reviewer",
    role: "Locks final briefing, timed script, and SQLite outcome memory.",
  },
];

const guarantees = [
  {
    metric: "0%",
    title: "Zero Game Automation",
    detail: "Never taps, injects input, or touches game memory. You deploy every troop and spell.",
  },
  {
    metric: "44×44",
    title: "Zoom-Proof Tile Math",
    detail: "Median building-footprint calibration handles any screen crop or emulator zoom.",
  },
  {
    metric: "100%",
    title: "Offline Deterministic Mode",
    detail: "Full spatial heatmaps, guardrails, and attack scoring work even without API keys.",
  },
];

export default function Home() {
  return (
    <main className="landing-page">
      <a className="skip-link" href="#features">
        Skip to main content
      </a>

      <div className="hero-bg" id="top">
        <header className="site-header">
          <a className="brand" href="#top" aria-label="Vizzard home">
            <Image
              src="/wizard2.webp"
              alt=""
              width={32}
              height={32}
              className="brand__badge"
            />
            <span>Vizzard</span>
          </a>
          <nav className="main-nav" aria-label="Main navigation">
            <a href="#features">Radar Grid</a>
            <a href="#how-it-works">Agent Pipeline</a>
            <a href="#built-for-players">Fair Play</a>
          </nav>
          <div className="header-actions">
            <a
              className="header-cta header-cta--apk"
              href="/vizzard.apk"
              download="vizzard.apk"
            >
              Download APK
            </a>
            <Link className="header-cta" href="/war-room">
              Open War Room
            </Link>
          </div>
        </header>

        <section className="hero section-shell">
          <div className="hero-copy">
            <h1>
              Scout smarter.
              <br />
              <span>Strike with a plan.</span>
            </h1>
            <div className="hero-actions">
              <Link className="button button--primary" href="/war-room">
                Open War Room
                <span aria-hidden="true">→</span>
              </Link>
              <a
                className="button button--apk"
                href="/vizzard.apk"
                download="vizzard.apk"
              >
                Download Android APK
                <span aria-hidden="true">↓</span>
              </a>
            </div>
          </div>
        </section>
        <div className="hero-bottom" aria-hidden="true" />
      </div>

      {/* SECTION 1: Visual Tactical Grid + 3 Visual Capability Blocks */}
      <section className="feature-section section-shell" id="features">
        <div className="section-heading">
          <div>
            <h2>See every weak side before you drop.</h2>
          </div>
          <p>
            Deterministic 44×44 air and ground DPS math—language models advise and re-rank without
            ever fabricating troop counts or tile coordinates.
          </p>
        </div>

        <div className="radar-showcase">
          <div className="radar-visual">
            <Image
              src="/tactical-grid.jpg"
              alt="Isometric 44 by 44 Clash of Clans base tactical grid showing attack funnel vectors, target spell rings, and defense threat zones"
              width={1280}
              height={720}
              className="radar-visual__img"
              priority
            />
            <div className="radar-hud-chips" aria-hidden="true">
              <span className="hud-chip">TH16 · 44×44 GRID</span>
              <span className="hud-chip hud-chip--lime">ENTRY: NW WEAK SIDE</span>
              <span className="hud-chip">KILL ZONE: FREEZE @ 0:42</span>
            </div>
          </div>

          <div className="feature-stack">
            {capabilities.map((item) => (
              <article className="feature-block" key={item.code}>
                <span className="feature-block__num">{item.code}</span>
                <div>
                  <h3>{item.title}</h3>
                  <p>{item.description}</p>
                </div>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* SECTION 2: Multi-Agent Pipeline Diagram + Live HUD Preview Visual */}
      <section className="process-section section-shell" id="how-it-works">
        <div className="section-heading">
          <div>
            <h2>Scout. Critique. Execute.</h2>
          </div>
          <p>
            Four agents debate your matchup in real time—automatically catching rule conflicts and
            uncountered defenses before your 3-minute clock starts.
          </p>
        </div>

        <div className="pipeline-layout">
          <div className="pipeline-diagram" aria-label="Multi-agent pipeline flow">
            {pipelineNodes.map((node, index) => (
              <div className="pipeline-step-wrap" key={node.step}>
                <article className="pipeline-node">
                  <div className="pipeline-node__top">
                    <span className="step-number">{node.step}</span>
                  </div>
                  <h3>{node.agent}</h3>
                  <p>{node.role}</p>
                  {node.loop && <span className="loop-pill">↺ {node.loop}</span>}
                </article>
                {index < pipelineNodes.length - 1 && (
                  <svg
                    className="pipeline-arrow"
                    viewBox="0 0 36 24"
                    aria-hidden="true"
                  >
                    <path
                      d="M2 12 H30 M23 5 L31 12 L23 19"
                      fill="none"
                      stroke="#c8f169"
                      strokeWidth="2.5"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                )}
              </div>
            ))}
          </div>

          <div className="hud-preview" aria-label="Android floating overlay preview">
            <div className="hud-preview__header">
              <div className="hud-preview__title">
                <Image
                  src="/wizard1.webp"
                  alt="Vizzard floating overlay icon"
                  width={44}
                  height={44}
                  className="hud-preview__pill"
                />
                <div>
                  <h3>QC Hybrid · Enter West</h3>
                </div>
              </div>
              <span className="hud-preview__timer">02:48</span>
            </div>

            <div className="hud-odds-row">
              <div className="hud-odd">
                <span>1★</span>
                <strong>98%</strong>
              </div>
              <div className="hud-odd">
                <span>2★</span>
                <strong>91%</strong>
              </div>
              <div className="hud-odd hud-odd--best">
                <span>3★</span>
                <strong>74%</strong>
              </div>
            </div>

            <div className="hud-timeline">
              <div className="hud-step">
                <span>0:00</span>
                <p>Queen + 5× Healers at West corner</p>
              </div>
              <div className="hud-step is-active">
                <span>0:42</span>
                <p>Freeze Inferno + Scattershot core</p>
              </div>
              <div className="hud-step">
                <span>1:05</span>
                <p>Hogs + Miners + Warden behind Siege Barracks</p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* SECTION 3: Visual Fair-Play & Architecture Metrics */}
      <section className="player-section section-shell" id="built-for-players">
        <div className="section-heading">
          <div>
            <h2>You control every deployment.</h2>
          </div>
          <p>
            Built strictly as a read-only strategy companion—transparent odds, zero hidden
            automation.
          </p>
        </div>

        <div className="pillars-grid">
          {guarantees.map((item) => (
            <article className="pillar-item" key={item.title}>
              <div className="pillar-metric">{item.metric}</div>
              <h3>{item.title}</h3>
              <p>{item.detail}</p>
            </article>
          ))}
        </div>
      </section>

      {/* SECTION 4: Closing Call-to-Action */}
      <section className="closing-section section-shell">
        <div className="closing-banner">
          <div className="closing-banner__copy">
            <h2>Open the War Room or grab the Android APK.</h2>
            <p>Plan on desktop or run the floating read-only HUD right over Clash of Clans.</p>
          </div>
          <div className="closing-actions">
            <Link className="button button--primary" href="/war-room">
              Open War Room
              <span aria-hidden="true">→</span>
            </Link>
            <a
              className="button button--apk"
              href="/vizzard.apk"
              download="vizzard.apk"
            >
              Download Android APK
              <span aria-hidden="true">↓</span>
            </a>
          </div>
        </div>
      </section>

      {/* FOOTER: Clean, systematic layout preserving /hero-bg.png with subtle dark backdrop */}
      <footer className="site-footer">
        <div className="site-footer__inner">
          <div className="footer-grid">
            <div className="footer-brand-col">
              <a className="brand brand--footer" href="#top">
                <Image
                  src="/wizard2.webp"
                  alt=""
                  width={36}
                  height={36}
                  className="brand__badge"
                />
                <span>Vizzard</span>
              </a>
              <p className="footer-summary">
                CoC AI War Room — read-only base scouting, multi-agent strategy critique, and live
                3:00 raid callouts.
              </p>
            </div>

            <div className="footer-col">
              <h3>Platform</h3>
              <ul>
                <li>
                  <Link href="/war-room">War Room Dashboard</Link>
                </li>
                <li>
                  <a href="/vizzard.apk" download="vizzard.apk">
                    Download Android APK
                  </a>
                </li>
                <li>
                  <a href="#features">44×44 Radar Grid</a>
                </li>
                <li>
                  <a href="#how-it-works">Agent Pipeline</a>
                </li>
              </ul>
            </div>

            <div className="footer-col">
              <h3>System</h3>
              <ul>
                <li>44×44 Isometric DPS Engine</li>
                <li>LangGraph 4-Agent Critic Loop</li>
                <li>Official CoC Read-Only API</li>
                <li>SQLite Raid Outcome Memory</li>
              </ul>
            </div>
          </div>

          <div className="footer-bottom">
            <p>
              Decision support only. Unofficial Clash of Clans companion — not endorsed by
              Supercell.
            </p>
            <a className="footer-top-link" href="#top">
              Back to top ↑
            </a>
          </div>
        </div>
      </footer>
    </main>
  );
}
