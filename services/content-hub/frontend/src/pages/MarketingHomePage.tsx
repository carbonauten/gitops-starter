import { useState } from "react";

import { MarketingHeader } from "../components/marketing/MarketingHeader";
import { MarketingFooter } from "../components/marketing/MarketingFooter";
import { TechIllustration } from "../components/marketing/TechIllustration";
import {
  about,
  contact,
  hero,
  products,
  productsSection,
  projects,
  projectsSection,
  technology,
} from "../content/marketingSite";

export function MarketingHomePage() {
  const [submitted, setSubmitted] = useState(false);

  return (
    <div className="marketing-site">
      <MarketingHeader />

      <section className="mk-hero">
        <div className="mk-hero-inner">
          <p className="mk-eyebrow">{hero.eyebrow}</p>
          <p className="mk-hero-tagline">{hero.tagline}</p>
          <h1>{hero.headline}</h1>
          {hero.paragraphs.map((paragraph) => (
            <p className="mk-lede" key={paragraph.slice(0, 40)}>
              {paragraph}
            </p>
          ))}
          <p className="mk-lede mk-lede-emphasis">{hero.closing}</p>
          <a className="mk-cta" href={hero.ctaHref}>
            {hero.cta}
          </a>
        </div>
      </section>

      <section id="produkte" className="mk-section mk-section-dark">
        <div className="mk-section-inner">
          <p className="mk-eyebrow">{productsSection.eyebrow}</p>
          <h2 className="mk-section-title">{productsSection.heading}</h2>
          <p className="mk-section-intro">{productsSection.intro}</p>
          <div className="mk-products-grid">
            {products.map((product) => (
              <div className="mk-product-card" key={product.title}>
                <h3>{product.title}</h3>
                <p>{product.description}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section id="projekte" className="mk-section mk-section-light">
        <div className="mk-section-inner">
          <p className="mk-eyebrow mk-eyebrow-on-light">{projectsSection.eyebrow}</p>
          <h2 className="mk-section-title">{projectsSection.heading}</h2>
          <p className="mk-section-intro mk-section-intro-on-light">{projectsSection.intro}</p>
          <div className="mk-projects-grid">
            {projects.map((project) => (
              <article className="mk-project-card" key={project.title}>
                <h3>{project.title}</h3>
                <p className="mk-project-subtitle">{project.subtitle}</p>
                <p>{project.description}</p>
                <a className="mk-text-link" href="#projekte">
                  {project.cta}
                </a>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section id="technologien" className="mk-section mk-section-dark">
        <div className="mk-section-inner">
          <div className="mk-tech-grid">
            <TechIllustration />
            <div>
              <p className="mk-eyebrow">{technology.eyebrow}</p>
              <h2 className="mk-section-title">{technology.heading}</h2>
              <p className="mk-section-intro">{technology.paragraph}</p>
            </div>
          </div>
          <div className="mk-tech-items">
            {technology.items.map((item) => (
              <article className="mk-tech-item" key={item.title}>
                <h3>{item.title}</h3>
                <p className="mk-tech-subtitle">{item.subtitle}</p>
                <p>{item.description}</p>
              </article>
            ))}
          </div>
          <a className="mk-cta" href={technology.ctaHref} style={{ marginTop: "1.5rem" }}>
            {technology.cta}
          </a>
        </div>
      </section>

      <section id="ueber" className="mk-section mk-section-light">
        <div className="mk-section-inner mk-about-stack">
          <p className="mk-eyebrow mk-eyebrow-on-light">{about.eyebrow}</p>
          <h2 className="mk-section-title">{about.heading}</h2>
          <blockquote className="mk-quote">{about.quote}</blockquote>
          {about.paragraphs.map((paragraph) => (
            <p className="mk-body" key={paragraph.slice(0, 48)}>
              {paragraph}
            </p>
          ))}

          <h3 className="mk-subheading">{about.questionsHeading}</h3>
          <ul className="mk-list">
            {about.questions.map((question) => (
              <li key={question}>{question}</li>
            ))}
          </ul>

          <p className="mk-body">{about.founding}</p>

          <h3 className="mk-subheading">{about.principlesHeading}</h3>
          <ul className="mk-list mk-list-compact">
            {about.principles.map((principle) => (
              <li key={principle}>{principle}</li>
            ))}
          </ul>

          <p className="mk-body">{about.closing}</p>
          <a className="mk-cta" href={about.ctaHref}>
            {about.cta}
          </a>
        </div>
      </section>

      <section id="kontakt" className="mk-section mk-section-light">
        <div className="mk-section-inner">
          <h2 className="mk-section-title">{contact.heading}</h2>
          {submitted ? (
            <p>Danke, wir melden uns.</p>
          ) : (
            <form
              className="mk-contact-form"
              onSubmit={(event) => {
                event.preventDefault();
                setSubmitted(true);
              }}
            >
              <div className="mk-contact-row">
                <label>
                  {contact.nameLabel}
                  <input type="text" name="name" required />
                </label>
                <label>
                  {contact.emailLabel}
                  <input type="email" name="email" required />
                </label>
              </div>
              <label>
                {contact.messageLabel}
                <textarea name="message" required />
              </label>
              <button type="submit" className="mk-cta" style={{ justifySelf: "start" }}>
                {contact.submit}
              </button>
            </form>
          )}
        </div>
      </section>

      <MarketingFooter />
    </div>
  );
}
