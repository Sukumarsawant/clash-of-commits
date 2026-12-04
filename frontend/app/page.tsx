const features = [
  {
    title: "Spot key defenses",
    description:
      "Keep notes on defenses and possible entry routes together while you scout a base.",
  },
  {
    title: "Review an attack outline",
    description:
      "Use a short target checklist to organize your thinking before you deploy.",
  },
  {
    title: "Stay in control",
    description:
      "Vizzard offers suggestions. You choose the troops, placements, and timing.",
  },
];

const steps = [
  {
    number: "01",
    title: "Inspect the base",
    description:
      "Look for defenses and entry routes that matter to your chosen army.",
  },
  {
    number: "02",
    title: "Review the outline",
    description:
      "Check the suggested targets and checklist. Treat them as guidance, not ground truth.",
  },
  {
    number: "03",
    title: "Make the attack",
    description:
      "Choose your own troops, placements, and timing. Vizzard does not play for you.",
  },
];

export default function Home() {
  return (
    <main className="landing-page">
      <div className="hero-bg" id="top">
        <header className="site-header">
          <a className="brand" href="#top" aria-label="Vizzard home">
            Vizzard
          </a>
          <nav className="main-nav" aria-label="Main navigation">
            <a href="#features">Features</a>
            <a href="#how-it-works">How it works</a>
            <a href="#built-for-players">Built for players</a>
          </nav>
          <a className="header-cta" href="/war-room">
            Open War Room
          </a>
        </header>

        <section className="hero section-shell">
          <div className="hero-copy">
            <h1>
              Scout smarter.
              <br />
              <span>Strike with a plan.</span>
            </h1>
          </div>
        </section>
        <div className="hero-bottom" aria-hidden="true" />
      </div>

      <section className="feature-section section-shell" id="features">
        <div className="section-heading">
          <h2>Plan before you deploy.</h2>
          <p>
            Bring scouting notes, target priorities, and your attack checklist
            together before committing troops.
          </p>
        </div>
        <div className="feature-grid">
          {features.map((feature) => (
            <article className="feature-card" key={feature.title}>
              <h3>{feature.title}</h3>
              <p>{feature.description}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="process-section" id="how-it-works">
        <div className="section-shell process-inner">
          <div className="process-intro">
            <h2>Scout. Review. Decide.</h2>
            <p>
              Vizzard is an early prototype. Its analysis can be incomplete;
              check suggestions against the base and your army.
            </p>
            <a className="button button--light" href="/war-room">
              View the War Room
            </a>
          </div>
          <div className="steps-list">
            {steps.map((step) => (
              <article className="step-card" key={step.number}>
                <span className="step-number">{step.number}</span>
                <div>
                  <h3>{step.title}</h3>
                  <p>{step.description}</p>
                </div>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section className="player-section section-shell" id="built-for-players">
        <div className="player-panel">
          <div className="player-panel__copy">
            <h2>You stay in command.</h2>
            <p>
              Vizzard provides notes and suggestions only. It does not tap,
              deploy troops, or control the game.
            </p>
            <ul className="principle-list">
              <li>You choose your army and attack route.</li>
              <li>You control every deployment and action.</li>
              <li>You decide whether a recommendation is useful.</li>
            </ul>
          </div>
        </div>
      </section>

      <section className="closing-section section-shell">
        <div className="closing-banner">
          <div>
            <h2>See the live War Room.</h2>
            <p>Review agent activity and start a battle plan.</p>
          </div>
          <a className="button button--primary" href="/war-room">
            Open War Room
          </a>
        </div>
      </section>

      <footer className="site-footer">
        <div className="site-footer__inner">
          <a className="brand brand--footer" href="#top">Vizzard</a>
          <p>
            A Clash of Clans scouting companion. Recommendations are advisory;
            you make every in-game move.
          </p>
          <a href="#top">Back to top ↑</a>
        </div>
      </footer>
    </main>
  );
}
