import { userStorage } from './userStorage';

export type WorkspaceSection =
  | 'graphs'
  | 'documents'
  | 'playground'
  | 'knowledge'
  | 'golden'
  | 'settings'
  | 'advisor';

export const ADVISOR_BETA_STORAGE_KEY = 'ragstudio.advisor-beta.v1';

export const SECTION_HASHES: Record<WorkspaceSection, string> = {
  graphs: '#/flowgraph',
  documents: '#/documents',
  playground: '#/playground',
  knowledge: '#/knowledge',
  golden: '#/golden',
  settings: '#/settings',
  advisor: '#/advisor',
};

const HASH_TO_SECTION: Record<string, WorkspaceSection> = {
  flowgraph: 'graphs',
  documents: 'documents',
  playground: 'playground',
  knowledge: 'knowledge',
  golden: 'golden',
  settings: 'settings',
  advisor: 'advisor',
};

export interface SectionMetadata {
  eyebrow: string;
  title: string;
  description: string;
  railLabel: string;
}

export const SECTION_METADATA: Record<WorkspaceSection, SectionMetadata> = {
  graphs: {
    eyebrow: 'WORKSPACE / FLOWGRAPH',
    title: 'Collega le idee. Costruisci le risposte.',
    description: 'Una pipeline, tutti i tuoi strumenti. Seleziona un nodo per iniziare.',
    railLabel: 'Flowgraph',
  },
  documents: {
    eyebrow: 'DOCUMENTI & INGESTION',
    title: 'Fonti, parsing, chunking e indici.',
    description: 'Carica documenti, configura il parsing, verifica l’anteprima e gestisci chunking e versioni indice.',
    railLabel: 'Documenti',
  },
  playground: {
    eyebrow: 'RISULTATI & PLAYGROUND',
    title: 'Playground RAG.',
    description: 'Fai una domanda, esplora le fonti citate e misura la qualità della risposta.',
    railLabel: 'Risultati',
  },
  knowledge: {
    eyebrow: 'CONOSCENZA GRAPHRAG',
    title: 'Connetti la conoscenza.',
    description: 'Crea un grafo dai documenti, esplora entità e relazioni e segui i percorsi.',
    railLabel: 'Conoscenza',
  },
  golden: {
    eyebrow: 'VALUTAZIONE / GOLDEN DATASET',
    title: 'Golden dataset.',
    description: 'Domande, risposte attese e fonti per valutare e confrontare le tue pipeline.',
    railLabel: 'Golden dataset',
  },
  settings: {
    eyebrow: 'IMPOSTAZIONI LABORATORIO',
    title: 'Account, modelli e integrazioni.',
    description: 'Gestisci profili Provider AI (Ollama, vLLM, OpenRouter), modelli, Skill, script Python, connessioni MCP, Jev/Laya e funzionalità sperimentali.',
    railLabel: 'Impostazioni',
  },
  advisor: {
    eyebrow: 'BETA / CONSULENTE DI PROGETTO',
    title: 'Progetta con gli esperti.',
    description: 'Definisci il progetto teorico e le proposte di pipeline RAG prima di passare al canvas.',
    railLabel: 'Consulente',
  },
};

export function isAdvisorBetaEnabled(
  storage: Pick<Storage, 'getItem'> = userStorage,
): boolean {
  try {
    return storage.getItem(ADVISOR_BETA_STORAGE_KEY) === 'true';
  } catch {
    return false;
  }
}

export function setAdvisorBetaEnabled(
  enabled: boolean,
  storage: Pick<Storage, 'setItem'> = userStorage,
): void {
  try {
    storage.setItem(ADVISOR_BETA_STORAGE_KEY, enabled ? 'true' : 'false');
  } catch {
    // Storage might be unavailable in restricted contexts.
  }
}

export function sanitizeSection(
  section: WorkspaceSection,
  advisorEnabled: boolean,
): WorkspaceSection {
  if (section === 'advisor' && !advisorEnabled) {
    return 'graphs';
  }
  return section;
}

export function sectionToHash(
  section: WorkspaceSection,
  advisorEnabled = true,
): string {
  return SECTION_HASHES[sanitizeSection(section, advisorEnabled)];
}

export function parseSectionFromHash(
  hash: string,
  options: { advisorEnabled?: boolean } = {},
): WorkspaceSection {
  const normalized = hash
    .trim()
    .replace(/^#/, '')
    .replace(/^\/+/, '')
    .replace(/\/+$/, '')
    .toLowerCase();
  const matched = HASH_TO_SECTION[normalized] ?? 'graphs';
  return sanitizeSection(matched, options.advisorEnabled ?? false);
}
