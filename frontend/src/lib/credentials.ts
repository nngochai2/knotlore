/** Whether the environment variables a config names are set on the server
 * (#144, ADR-0037). The API reports names and `is_set` only, never a value;
 * nothing here could show one. */

export type CredentialVariable = { field: string; name: string; is_set: boolean };

export type CredentialNoteTone = "ok" | "warn" | "info";

/** The line under an auth field. Only the *saved* config's names are
 * checked, so a name edited since the last save asks to be saved first. */
export function credentialNote(
  variables: CredentialVariable[] | undefined,
  field: string,
  typedName: string | undefined,
  savedName: string | undefined = typedName,
): { tone: CredentialNoteTone; text: string } | null {
  if (!variables || !typedName) return null;
  if (typedName !== savedName) return { tone: "info", text: `Save to check whether ${typedName} is set.` };
  const variable = variables.find((v) => v.field === field && v.name === typedName);
  if (!variable) return null;
  return variable.is_set
    ? { tone: "ok", text: `${typedName} is set on the server.` }
    : {
        tone: "warn",
        text: `${typedName} is not set on the server. Add it to the backend's .env and restart the backend.`,
      };
}
