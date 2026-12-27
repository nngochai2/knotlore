import type { LandingCard } from "@/lib/landing";

export function SourceIcon({ type }: { type: LandingCard["sourceType"] }) {
  return (
    <svg width="39" height="39" viewBox="0 0 40 40" aria-hidden="true">
      {type === "azure_devops" ? (
        <>
          <path
            fill="#0078d7"
            d="M3 14L16 3v6l16-5 5 3v26l-10 5-11-10h12V11L12 16v12l-9-4Z"
          />
          <path fill="#0953b4" d="m16 28 12 0 9 5-10 5Z" />
          <path fill="#219bf3" d="M3 14 16 3v6l-4 7-9 8Z" />
        </>
      ) : type === "docx" ? (
        <>
          <rect x="10" y="3" width="27" height="34" rx="3" fill="#1953af" />
          <path fill="#3489e4" d="M10 6q0-3 3-3h21q3 0 3 3v7H10Z" />
          <path fill="#2272d0" d="M10 13h27v8H10Z" />
          <path fill="#113e8c" d="M10 29h27v5q0 3-3 3H13Z" />
          <rect x="1" y="10" width="22" height="22" rx="2" fill="#124795" />
          <path
            stroke="white"
            strokeWidth="2.3"
            fill="none"
            d="m5.3 15.4 3.1 11h.7l2.8-10h.4l2.8 10h.6l3.1-11"
          />
        </>
      ) : (
        <>
          <path fill="#5b21b6" d="M4 30 8 12 22 2l9 11 5 19-11 7Z" />
          <path fill="#a78bfa" d="M8 12 22 2l-5 13L4 30Z" />
          <path fill="#8855ea" d="M22 2 31 13 25 25 17 15Z" />
          <path fill="#c4a2ff" d="M31 13 36 32 25 25Z" />
          <path fill="#7135d0" d="M4 30 17 15l-3 15 11 9Z" />
        </>
      )}
    </svg>
  );
}
