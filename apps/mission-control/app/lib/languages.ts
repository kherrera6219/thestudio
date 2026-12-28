/** The languages a film can be made in, as `studio/translate.py` lists them. */
export const LANGUAGES: readonly (readonly [code: string, name: string])[] = [
  ["en", "English"],
  ["es", "Spanish"],
  ["pt", "Portuguese"],
  ["fr", "French"],
  ["de", "German"],
  ["it", "Italian"],
  ["nl", "Dutch"],
  ["pl", "Polish"],
  ["tr", "Turkish"],
  ["id", "Indonesian"],
  ["uk", "Ukrainian"],
  ["hi", "Hindi"],
  ["ko", "Korean"],
  ["ja", "Japanese"],
  ["zh", "Chinese"],
];

export function languageName(code: string): string {
  return LANGUAGES.find(([one]) => one === code)?.[1] ?? code;
}
