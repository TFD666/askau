export interface AskAUOptions {
  /** Base URL of your AskAU server, e.g. "https://askau.example.com". Required. */
  apiBaseUrl: string;
  /** Your site identifier (informational; never an authorisation credential). */
  siteId?: string;
  /** Launcher and accent colour as a hex value. Default "#6d2077". */
  color?: string;
  /** Launcher placement. Default "right". */
  position?: "left" | "right";
  /** Launcher label and chat title (max 40 chars). Default "AskAU". */
  title?: string;
  /** Initial language. Default "en". */
  lang?: "en" | "hi" | "hinglish";
  /** Element to append the launcher and iframe to. Default document.body. */
  container?: HTMLElement;
}
export interface AskAUHandle { open(): void; close(): void; toggle(): void; destroy(): void; }
export declare function mountAskAU(options: AskAUOptions): AskAUHandle;
export declare class AskAUWidget extends HTMLElement { open(): void; close(): void; }
export declare function defineAskAUWidget(tag?: string): void;
declare global { interface HTMLElementTagNameMap { "askau-widget": AskAUWidget; } }
