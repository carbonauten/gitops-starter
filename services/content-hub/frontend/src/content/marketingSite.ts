/**
 * Copy for the public Elphen marketing site (home + legal pages).
 *
 * Body copy is aligned with "ELPHEN Website_Entwurf_04".
 * Legal placeholders in impressum/datenschutz ([…]) still need confirmation
 * before go-live.
 */

export const nav = {
  brandTagline: "regenerative products and ecosystems",
  links: [
    { label: "Produkte", href: "#produkte" },
    { label: "Projekte", href: "#projekte" },
    { label: "Technologien", href: "#technologien" },
    { label: "Über", href: "#ueber" },
  ],
  cta: "Elphen-Aktionär werden",
};

export const hero = {
  eyebrow: "ELPHEN AG",
  tagline: "regenerative products and ecosystems",
  headline: "Regenerativer Kapitalismus: Mehr zurückgeben, mehr erwirtschaften.",
  paragraphs: [
    "Elphen verwertet holzige Reststoffe und organische Abfälle und erzeugt daraus werthaltige Produkte. Dabei entstehen neuartige Materialien für eine Vielzahl industrieller Anwendungen sowie einzigartige Ökosysteme. Das Ziel: Bio-Alternativen wirtschaftlich überlegen zu machen.",
    "Grundlage dafür sind innovative Technologien, die günstige Preise, bessere Qualitäten und eine messbare ökologische Wirkung ermöglichen. So entsteht eine Form der Wertschöpfung, bei der wirtschaftlicher Erfolg die Regeneration vorantreibt.",
  ],
  closing:
    "Die besten Geschäfte sind die, bei denen am Ende alle mehr haben als vorher. Sogar die Umwelt. Wer sich als Aktionär an Elphen beteiligt, investiert in eine bessere Zukunft – auch in die eigene.",
  cta: "Elphen-Aktionär werden",
  ctaHref: "#kontakt",
};

export type ProductCategory = {
  title: string;
  description: string;
};

export const productsSection = {
  eyebrow: "Produkte",
  heading: "Weniger fossile Rohstoffe. Mehr Wert.",
  intro:
    "Was Elphen aus organischen Reststoffen herausholt, eröffnet ganz unterschiedlichen Industrien neue Möglichkeiten. Die Ambition dahinter: Die Produkte sollen sich nicht nur ökologisch, sondern gerade durch Qualität und Preis durchsetzen.",
  cta: "Zu den Produkten",
  ctaHref: "#produkte",
};

export const products: ProductCategory[] = [
  {
    title: "Compounds",
    description:
      "30–50 % Biokohlenstoff im Kunststoff für niedrige Preise und CO₂-negative Bilanzen sowie verbesserte Eigenschaften.",
  },
  {
    title: "Batterie",
    description:
      "Bio Hard Carbon u. a. aus Baumrinde als kostengünstiges Anodenmaterial für Natrium-Ionen-Batterien.",
  },
  {
    title: "Pyrolyseöle",
    description:
      "Günstiger Rohstoff für Biochemikalien, Biostimulanz mit bioziden Effekten, SAF, konzentrierte Essigsäure.",
  },
  {
    title: "Metallurgie, Energie",
    description:
      "Preiswerte Kokse, Pellets und Pulver als biogene Alternativen zu fossilen Kohlenstoffen.",
  },
  {
    title: "High Tech",
    description:
      "Biogene Ausgangsstoffe für Hochleistungsmaterialien wie Graphit und Graphen (in Entwicklung).",
  },
  {
    title: "Landwirtschaft",
    description:
      "Kostenloser Bodenhilfsstoff „CarbonFerm“ mit düngenden Effekten, Speicherung von CO₂, Wasser und Nährstoffen, um die Transformation der Landwirtschaft hin zu Bio attraktiv zu machen.",
  },
  {
    title: "Dezentrale Erneuerbare Energie",
    description: "Günstige grundlastfähige Abwärme für 30 €/MWh und Strom.",
  },
];

export type Project = {
  title: string;
  subtitle: string;
  description: string;
  cta: string;
};

export const projectsSection = {
  eyebrow: "Projekte",
  heading: "Gut fürs Geschäft. Gut fürs Klima.",
  intro:
    "Bei Elphen entstehen regenerative Ökosysteme, von denen die Gesellschaft, Wirtschaft und die Natur gleichermaßen profitieren.",
};

export const projects: Project[] = [
  {
    title: "XMTC",
    subtitle: "Regenerative Landwirtschaft — Biolebensmittel, die sich alle leisten können",
    description:
      "Mit XMTC (X Million Trees & Crops), Biokohle und CarbonFerm entstehen neuartige, hochproduktive Agroforstsysteme mit gleich mehreren Einnahmequellen für Investoren und Landwirte: Nutzholz, landwirtschaftliche Erträge und CO₂-Zertifikate, alles tokenisiert und transparent. Entstehende Erntereste und Restholz werden wiederum zum Rohstoff für CarbonFerm und damit für neues Wachstum. So entsteht ein Kreislauf, der Biolebensmittel günstiger macht.",
    cta: "Mehr erfahren",
  },
  {
    title: "EUSIB | European Sodium Ion Battery",
    subtitle: "Die Zukunft der Energiespeicherung wächst nach.",
    description:
      "Natrium-Batterien made in Europe: Elphen macht Baumrinde zum Rohstoff für Europas Batterieindustrie. Damit ist das Potenzial längst nicht ausgeschöpft: Die Pyrolyse liefert auch die Prozessenergie für die Zellfertigung und die CO₂-negativen Compounds für die Kunststoffgehäuse der NIB-Zellen. Bei EUSIB kommt all das in dezentralen Fabrikkonzepten für Natrium-Ionen-Batterien zusammen. Elphen setzt dabei auf Spezialbatterien und den wachsenden Markt für stationäre Energiespeichersysteme (BESS). Ein potenzieller Standort mit bis zu 2 GWh/Jahr NIB existiert bereits mit der ehemaligen Batterie-Fabrik von S-Volt im saarländischen Heusweiler.",
    cta: "Projekte ansehen",
  },
];

export type Technology = {
  title: string;
  subtitle: string;
  description: string;
};

export const technology = {
  eyebrow: "Technologien",
  heading: "Weltweit einzigartige Verfahren",
  // Grammar fixed from Entwurf: "In die Entwicklung … basieren" → "Die Entwicklung … basiert".
  paragraph:
    "Die Entwicklung der Elphen-Technologien basiert auf Jahrzehnten praktischer Erfahrung in Chemie, Pyrolyse und industriellem Anlagenbau. So entstanden einzigartige Verfahrenstechniken: flexibel beim Biomasse-Input, robust im Dauerbetrieb, steuerbare Prozesse, effizient beim Output und wirtschaftlich bei CAPEX und OPEX.",
  cta: "Technologien entdecken",
  ctaHref: "#technologien",
  items: [
    {
      title: "Pyrolyse",
      subtitle: "Ein Rohstoff. Drei Grundprodukte. Eine überragende Bilanz.",
      description:
        "Aus holzigen Reststoffen entstehen Biokohle, Pyrolyseöl und Synthesegas zu annähernd gleichen Teilen. Verarbeitung von lediglich geschreddertem Altholz A1–A4 und anderen Holzresten, keine drehenden Teile für Dauerbetrieb, steuerbare Temperaturen und trockene Biokohle machen den entscheidenden Unterschied. Die benötigte thermische Energie entsteht direkt aus dem Prozess heraus, wovon 90 % als Überschuss für die Erzeugung von grundlastfähiger, kostenloser Wärme und Dampf sowie zur Stromerzeugung genutzt werden kann.",
    },
    {
      title: "Fermentation",
      subtitle: "Mikroorganismen sind die besten Chemiker.",
      description:
        "Mit einer eigens entwickelten Fermentationstechnologie verwertet Elphen pflanzliche und tierische Reststoffe. Das vermeidet große Mengen an Methan und CO₂, reduziert die Entsorgungskosten und führt zu günstigen, hochwertigen Produkten für die Landwirtschaft sowie Futtermittel für Katzen, Hunde und Fische. In Kombination mit Biokohlenstoff entstehen daraus die Produkte „CarbonFerm Soil“ und „CarbonFerm Animal“.",
    },
    {
      title: "Purifikation",
      subtitle: "100 % Kohlenstoff C-fix",
      description:
        "Durch die mechanische und biochemische Aufreinigung von holzigen Reststoffen wie Rinde produziert Elphen biogene Kohlenstoffe mit 100 % Kohlenstoffanteil für industrielle Anwendungen in Batterien und Superkondensatoren, Kunststoffen, Elektronik und Sensorik sowie den Hochleistungsmaterialien Graphenen und Grafiten.",
    },
  ] satisfies Technology[],
};

export const about = {
  eyebrow: "Über Elphen",
  heading: "Günstig. Gut. Grün.",
  quote:
    "„Bio muss billig werden für alle. Um das zu schaffen, suchten wir 2027 geeignete Technologien, Produkte und Ecosysteme … Aber wir fanden nichts, also haben wir es selbst gemacht.“",
  paragraphs: [
    "Elphen ist vor allem eines: Haltung, um den Problemlöser „Regenerativer Kapitalismus“ attraktiv zu machen. Also die Symbiose zwischen der überlebenswichtigen Erneuerung der Ökosysteme und einem marktbasierten Gemeinwohl.",
    "Elphen ist ein außergewöhnliches Green-Tech-Unternehmen mit Verantwortung für die Gesellschaft und dem Anspruch, dass die Preisführerschaft durch grüne Produkte die fossilen Pendants verdrängt, das beste Marketing ist und von selbst die Nachfrage skaliert.",
    "Dazu denkt Elphen nicht in Technologien, sondern von der grundsätzlichen Überlebensproblematik und den Märkten aus den damit verbundenen Szenarien, quasi von hinten ganz groß bis nach vorne ganz klein zum Individuum.",
  ],
  questionsHeading: "Leitfragen",
  questions: [
    "Wie kann die Selbstzerstörung der Zivilisation schnellstmöglich aufgehalten werden?",
    "Wie kann es funktionieren, dass eine kapitalistische Wirtschaft der Natur mehr zurückgibt, als sie ihr entnommen hat?",
    "Wie können die dafür notwendigen niedrigen Preise erreicht werden?",
    "Wie müssen Produkte beschaffen sein und produziert werden, damit dies möglich ist?",
    "Welche Abfälle und Reststoffe sind geeignet?",
    "Welche Technologien und Verfahren mit niedrigen CAPEX und OPEX und industriellen Dimensionen braucht es dafür?",
    "Was und wen braucht es dazu?",
    "Wo überall kann dies am besten gestern auf dem Planeten umgesetzt werden?",
  ],
  founding:
    "Elphen wurde gegründet von Menschen mit jahrzehntelanger Erfahrung und Fachexpertise, wissenschaftlicher Neugier und dem gemeinsamen Anspruch, wichtige Dinge zum Wohle aller besser zu machen. Denn was gut für die Umwelt ist, lohnt sich auch für die Wirtschaft und Gesellschaft.",
  principlesHeading: "In der Praxis heißt das:",
  principles: [
    "Wachsen durch Teilen.",
    "Die bessere Idee schlägt die gute.",
    "Arbeiten im Netzwerk.",
    "Entscheidungen selbst treffen.",
    "Mit Mut machen, Fehler sind gut.",
    "Freude am Tun.",
    "Stolz ein Elph zu sein (m/w/d).",
  ],
  closing:
    "Der Name Elphen steht für ein Ideal: gemeinsam mehr erreichen und wirtschaftlichen Erfolg zu Gunsten der Natur und der Menschen erzielen. Eine in die Zeit passende Lösung, die nicht aufzuhalten ist.",
  cta: "Mehr über Elphen",
  ctaHref: "#ueber",
};

export const contact = {
  heading: "Elphen-Aktionär werden",
  nameLabel: "Name",
  emailLabel: "E-Mail-Adresse",
  messageLabel: "Nachricht",
  submit: "Anfrage senden",
};

export const footer = {
  companyName: "Elphen AG",
  // Confirm before publishing.
  addressLines: ["[Straße Nr.]", "[PLZ Ort]"],
  contactEmail: "info@elphen.ag",
  phone: "[Telefonnummer]",
  links: [
    { label: "Impressum", href: "/impressum" },
    { label: "Datenschutz", href: "/datenschutz" },
  ],
};

export const impressum = {
  title: "Impressum",
  sections: [
    {
      heading: "Angaben gemäß § 5 TMG",
      lines: [
        "Elphen AG",
        "[Straße Nr.]",
        "[PLZ Ort]",
        "",
        "Handelsregister: [Registergericht, HRB-Nummer]",
        "Vertreten durch: [Name des Vorstands/der Geschäftsführung]",
        "",
        "Kontakt:",
        "E-Mail: info@elphen.ag",
        "Telefon: [Telefonnummer]",
        "",
        "Umsatzsteuer-ID gemäß § 27a UStG: [USt-IdNr.]",
      ],
    },
    {
      heading: "Verantwortlich für den Inhalt nach § 18 Abs. 2 MStV",
      lines: ["[Name, Anschrift wie oben]"],
    },
    {
      heading: "Streitschlichtung",
      lines: [
        "Die Europäische Kommission stellt eine Plattform zur Online-Streitbeilegung (OS) " +
          "bereit: https://ec.europa.eu/consumers/odr/. Wir sind zur Teilnahme an einem " +
          "Streitbeilegungsverfahren vor einer Verbraucherschlichtungsstelle [nicht/zur Teilnahme " +
          "bereit] – Angabe vor Veröffentlichung prüfen.",
      ],
    },
  ],
};

export const datenschutz = {
  title: "Datenschutz",
  sections: [
    {
      heading: "1. Verantwortlicher",
      lines: ["Elphen AG, [Straße Nr.], [PLZ Ort], info@elphen.ag"],
    },
    {
      heading: "2. Erhebung und Verarbeitung personenbezogener Daten",
      lines: [
        "[Noch zu bestätigen – hier die tatsächlich erhobenen Daten beschreiben, z. B. Kontaktformular, " +
          "Server-Logs, Cookies/Tracking-Tools. Dieser Platzhaltertext ersetzt keine " +
          "rechtliche Prüfung.]",
      ],
    },
    {
      heading: "3. Ihre Rechte",
      lines: [
        "Sie haben das Recht auf Auskunft, Berichtigung, Löschung, Einschränkung der " +
          "Verarbeitung, Datenübertragbarkeit und Widerspruch gemäß Art. 15–21 DSGVO. Wenden " +
          "Sie sich dazu an info@elphen.ag.",
      ],
    },
    {
      heading: "4. Kontakt Datenschutzbeauftragter",
      lines: ["[Falls vorhanden: Name und Kontaktdaten des Datenschutzbeauftragten einfügen.]"],
    },
  ],
};
