/** Which step of the Ingest wizard (Source, Destination, Path & config,
 * Review & run) a visit opens on (#77). */
import type { Instance } from "@/api/instances";

/** "Run again" (`?instance_id=`, ADR-0026) has nothing left to choose, so it
 * opens on Review & run; anything else starts at Source. */
export function openingStep(instanceId: string | null): number {
  return instanceId ? 4 : 1;
}

/** Where "Run again" settles once the instances list has loaded: an instance
 * with no run yet still needs a config, and a deleted one can't be re-run. */
export function runAgainStep(instance: Pick<Instance, "last_config_id"> | undefined): number {
  if (!instance) return 1;
  return instance.last_config_id ? 4 : 3;
}

/** The sinks a new run starts with: the only one there is, or none, so that
 * with a choice to make the user makes it. */
export function defaultSinks(options: { value: string }[]): string[] {
  return options.length === 1 ? [options[0]!.value] : [];
}
