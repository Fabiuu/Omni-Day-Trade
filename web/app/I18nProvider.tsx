'use client';
// i18n (etapa 2): provedor + seletor PT/EN/ES do painel.
// A traducao e aplicada sobre o texto renderizado (nos de texto e
// atributos aria-label/title/placeholder) a partir do dicionario de
// lib/i18n: cobre componentes server e client, rotulos vindos das
// libs do painel e o mesmo front no app do PC (export estatico), sem
// reescrever cada call site. O original PT de cada no e guardado e
// restaurado ao voltar para PT; texto novo do React vira o novo
// original. Sem chave no dicionario, fica o PT (fallback).
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { HTML_LANG, LANGS, Lang, loadLang, saveLang, translate } from '../lib/i18n';

type I18nCtx = { lang: Lang; setLang: (l: Lang) => void; t: (s: string) => string };
const Ctx = createContext<I18nCtx>({ lang: 'pt', setLang: () => {}, t: (s) => s });
export const useI18n = () => useContext(Ctx);

const ATTRS = ['aria-label', 'title', 'placeholder'];
type Original = { original: string; applied: string };

function aplicar(lang: Lang, textos: WeakMap<Text, Original>, attrs: WeakMap<Element, Map<string, Original>>) {
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const pai = node.parentElement;
      if (!pai || pai.closest('[data-i18n-skip],script,style,textarea')) return NodeFilter.FILTER_REJECT;
      return node.nodeValue && /[A-Za-zÀ-ÿ]{2,}/.test(node.nodeValue)
        ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
    },
  });
  const nos: Text[] = [];
  while (walker.nextNode()) nos.push(walker.currentNode as Text);
  for (const no of nos) {
    const atual = no.nodeValue ?? '';
    const guardado = textos.get(no);
    const original = guardado && atual === guardado.applied ? guardado.original : atual;
    const novo = translate(lang, original);
    textos.set(no, { original, applied: novo });
    if (novo !== atual) no.nodeValue = novo;
  }
  for (const el of document.body.querySelectorAll('[aria-label],[title],[placeholder]')) {
    if (el.closest('[data-i18n-skip]')) continue;
    let mapa = attrs.get(el);
    if (!mapa) { mapa = new Map(); attrs.set(el, mapa); }
    for (const nome of ATTRS) {
      const atual = el.getAttribute(nome);
      if (atual === null) continue;
      const guardado = mapa.get(nome);
      const original = guardado && atual === guardado.applied ? guardado.original : atual;
      const novo = translate(lang, original);
      mapa.set(nome, { original, applied: novo });
      if (novo !== atual) el.setAttribute(nome, novo);
    }
  }
}

const ROTULO: Record<Lang, string> = { pt: 'Português', en: 'English', es: 'Español' };

export default function I18nProvider({ children }: { children: React.ReactNode }) {
  const [lang, setLangState] = useState<Lang>('pt');
  const textos = useRef(new WeakMap<Text, Original>());
  const attrs = useRef(new WeakMap<Element, Map<string, Original>>());
  const aplicando = useRef(false);

  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    saveLang(window.localStorage, l);
  }, []);

  useEffect(() => { setLangState(loadLang(window.localStorage)); }, []);

  useEffect(() => {
    document.documentElement.lang = HTML_LANG[lang];
    const roda = () => {
      if (aplicando.current) return;
      aplicando.current = true;
      try { aplicar(lang, textos.current, attrs.current); } finally { aplicando.current = false; }
    };
    roda();
    let agendado = false;
    const observer = new MutationObserver(() => {
      if (aplicando.current || agendado) return;
      agendado = true;
      queueMicrotask(() => { agendado = false; roda(); });
    });
    observer.observe(document.body, {
      childList: true, subtree: true, characterData: true,
      attributes: true, attributeFilter: ATTRS,
    });
    return () => observer.disconnect();
  }, [lang]);

  const t = useCallback((s: string) => translate(lang, s), [lang]);

  return (
    <Ctx.Provider value={{ lang, setLang, t }}>
      {children}
      <div className="v7-lang v7-glass" role="group" aria-label={translate(lang, 'Idioma')} data-i18n-skip>
        {LANGS.map((l) => (
          <button key={l} type="button" lang={HTML_LANG[l]} aria-pressed={lang === l}
            aria-label={ROTULO[l]} className={lang === l ? 'on' : ''}
            onClick={() => setLang(l)}>{l.toUpperCase()}</button>
        ))}
      </div>
    </Ctx.Provider>
  );
}
