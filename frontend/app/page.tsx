import Image from "next/image";
import Reveal from "@/components/Reveal";

const GITHUB = "https://github.com/Sukumarsawant/clash-of-commits";

const jobs = [
  ["Scout", "Read every defense and its level from a screenshot, checked against what that Town Hall can have."],
  ["Attack", "Armies built for the base, with 1, 2 and 3 star chances, entry side and spell timing."],
  ["Upgrade", "Scout your own village once. Vizzard says what to start now, around your war schedule."],
  ["Layout", "A ghost base on your grid shows where every building goes, with full air and ground coverage."],
  ["Overlay", "Circles on your screen show where to drop each troop, and each step is spoken aloud."],
  ["Agents", "The War Discussion Room shows the whole team talking: proposals, critiques, rejections, every past run."],
];

const steps = [
  ["1", "Scout", "Open a base or your own village and press Scout. Everything is read from screenshots."],
  ["2", "Review", "The agents propose, critique and revise. You see the plan and the reasons behind it."],
  ["3", "Decide", "Follow the circles or ignore them. Vizzard never taps, deploys or plays for you."],
];

function PhoneOverlay() {
  return (
    <div className="phone" aria-hidden="true">
      <div className="phone__screen phone__screen--village">
        <div className="ov">
          <div className="ov__bar">
            <b>Vizzard</b>
            <span>◎ ⌖ ◐ ✕</span>
          </div>
          <p className="ov__h">Upgrade Suggestions</p>
          <p className="ov__t">
            <b>START NOW</b>
            <br />
            Builder 1: Air Defense 13→14
            <br />
            Builder 2: Inferno Tower 7→8
            <br />
            Lab: research Hog Rider
          </p>
          <p className="ov__t">
            <b>WAR</b>
            <br />
            Attacks start in 2.0d. Defense upgrades must finish before.
          </p>
          <div className="ov__btn">NEXT</div>
        </div>
        <span className="ring ring--a" />
        <span className="ring ring--b" />
      </div>
    </div>
  );
}

function PhoneDash() {
  const rows: [string, string, string][] = [
    ["Tactician", "PROPOSAL", "Electro Dragons + Dragons, enter top-left."],
    ["Critic", "REJECTED", "No Freeze for the Infernos on the path."],
    ["Tactician", "ROUND 2", "Added 3 Freeze, moved the funnel."],
    ["Reviewer", "VERDICT", "Go with the revised plan: 3★ 41%."],
  ];
  return (
    <div className="phone phone--right" aria-hidden="true">
      <div className="phone__screen phone__screen--dash">
        <p className="dash__t">War Discussion Room</p>
        {rows.map(([who, kind, text]) => (
          <div className={`dash__row${kind === "REJECTED" ? " is-bad" : ""}`} key={text}>
            <span>
              <b>{who}</b> {kind}
            </span>
            <em>{text}</em>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function Home() {
  return (
    <div className="site">
      <a className="skip" href="#content">
        Skip to content
      </a>
      <header className="nav">
        <div className="nav__in">
          <a className="nav__brand" href="#top" aria-label="Vizzard home">
            <Image src="/wizard1.webp" alt="" width={34} height={34} priority />
            <span>VIZZARD</span>
          </a>
          <nav className="nav__links" aria-label="Main navigation">
            <a href="#what">What it does</a>
            <a href="#how">How it works</a>
            <a href="#github">GitHub</a>
          </nav>
          <a className="nav__dl" href="/vizzard.apk" download>
            Download APK
          </a>
        </div>
      </header>

      <main id="content">
      <section className="banner" id="top">
        <div className="banner__art" aria-hidden="true" />
        <div className="banner__crowd" aria-hidden="true" />
        <div className="banner__copy">
          <h1 className="logo">
            Vizzard
          </h1>
          <p className="banner__tag">Scout smarter. Strike with a plan.</p>
        </div>
      </section>

      <section className="band band--light">
        <div className="band__in band__in--split">
          <PhoneOverlay />
          <div className="band__text">
            <h2>Plan before you deploy!</h2>
            <p>
              Vizzard is an Android overlay and a team of AI agents for Clash of Clans. They read the base, plan the
              attack and tell you what to upgrade, while you stay in command of every tap. It only draws and speaks.
              It never plays for you.
            </p>
            <div className="actions">
              <a className="btn btn--black" href="/vizzard.apk" download>
                Download APK
              </a>
              <a className="btn btn--line" href={GITHUB} target="_blank" rel="noreferrer">
                View on GitHub
              </a>
            </div>
          </div>
        </div>
      </section>

      <section className="band band--art" id="what">
        <div className="band__in band__in--split band__in--flip">
          <div className="band__text band__text--light">
            <h2>One overlay. Six jobs.</h2>
            <dl className="jobs">
              {jobs.map(([t, d]) => (
                <div key={t}>
                  <dt>{t}</dt>
                  <dd>{d}</dd>
                </div>
              ))}
            </dl>
          </div>
          <PhoneDash />
        </div>
      </section>

      <section className="band band--light band--plain" id="how">
        <div className="band__in">
          <Reveal>
            <h2 className="center">How it works</h2>
          </Reveal>
          <ol className="steps">
            {steps.map(([n, t, d], i) => (
              <Reveal key={n} delay={i * 80}>
                <li>
                  <span className="steps__n">{n}</span>
                  <h3>{t}</h3>
                  <p>{d}</p>
                </li>
              </Reveal>
            ))}
          </ol>
          <p className="fine">
            Vizzard is an early project. Its analysis can be wrong, so check suggestions against the base and your
            army.
          </p>
        </div>
      </section>

      <section className="band band--amber">
        <div className="band__in band__in--cta">
          <h2>Ready to scout?</h2>
          <a className="btn btn--black" href="/vizzard.apk" download>
            Download APK
          </a>
          <Image className="cta__wiz" src="/wizard2.webp" alt="The Vizzard wizard mascot holding a flame" width={190} height={190} />
        </div>
      </section>

      <section className="band band--light band--plain" id="github">
        <div className="band__in">
          <h2 className="center">Open source</h2>
          <div className="repo">
            <h3>
              <a href={GITHUB} target="_blank" rel="noreferrer">
                Sukumarsawant/clash-of-commits
              </a>
            </h3>
            <p>
              The whole project: the FastAPI backend with the LangGraph agent team, the Android overlay and app, and
              this website.
            </p>
            <p>Python · TypeScript · Java</p>
            <p>
              <a href={GITHUB} target="_blank" rel="noreferrer">
                View on GitHub →
              </a>
            </p>
          </div>
        </div>
      </section>

      </main>

      <footer className="foot">
        <div className="foot__in">
          <nav aria-label="Footer links">
            <a href="/vizzard.apk" download>
              Download APK
            </a>
            <a href="/war-room">War Room</a>
            <a href={GITHUB} target="_blank" rel="noreferrer">
              GitHub
            </a>
          </nav>
          <p>
            Vizzard is a fan-made scouting companion and is not affiliated with Supercell. Clash of Clans is a
            trademark of Supercell. Recommendations are advisory; you make every in-game move.
          </p>
          <a className="foot__top" href="#top">
            Back to top ↑
          </a>
        </div>
      </footer>
    </div>
  );
}
