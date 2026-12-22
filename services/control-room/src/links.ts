export const REPOSITORY = "https://github.com/vpetreski/ballast";
export const moduleUrl = (name: string): string => `${REPOSITORY}/tree/main/services/${name}`;
export const fileUrl = (path: string): string => `${REPOSITORY}/blob/main/${path}`;

export const ARTICLE = "https://vanja.io/ballast/";
/** Set to true once the article is published. Until then the page does not mention it. */
export const ARTICLE_IS_PUBLISHED: boolean = false;
