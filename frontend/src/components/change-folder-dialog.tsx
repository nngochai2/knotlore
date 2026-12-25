/** Points an instance at its moved folder (#125). Mounted only while open, so
 * each opening starts from the instance's current path. */
import * as React from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { changeSourcePath, type Instance } from "@/api/instances";
import { runtimeQuery } from "@/api/runtime";
import { useConfirm } from "@/components/confirm-dialog";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { toast } from "@/hooks/use-toast";
import { folderChangeProblem, newFolderPath, type FolderChangeProblem } from "@/lib/folder-change";
import { sourcePathHint, sourcePathPlaceholder } from "@/lib/registry";

export function ChangeFolderDialog({ instance, onClose }: { instance: Instance; onClose: () => void }) {
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [typed, setTyped] = React.useState(instance.source_path);
  const [problem, setProblem] = React.useState<FolderChangeProblem | null>(null);
  const path = newFolderPath(typed, instance.source_path);
  const docker = useQuery(runtimeQuery).data?.docker ?? null;

  const change = useMutation({
    mutationFn: (next: string) => changeSourcePath(instance.id, next),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["instance", instance.id] });
      queryClient.invalidateQueries({ queryKey: ["instances"] });
      toast({ title: "Folder changed", description: "Run again to read it." });
      onClose();
    },
    onError: (error: unknown) => {
      const found = folderChangeProblem(error);
      if (found) setProblem(found);
      else toast({ variant: "destructive", title: "Couldn't change the folder" });
    },
  });

  async function submit() {
    if (path === null || change.isPending) return;
    setProblem(null);
    const confirmed = await confirm({
      title: "Change this instance's folder?",
      description: `Documents that aren't in the new folder will be removed from the graph on the next run. New folder: ${path}`,
      confirmLabel: "Change folder",
    });
    if (confirmed) change.mutate(path);
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Change folder</DialogTitle>
          <DialogDescription>{sourcePathHint(instance.source_type, docker)}</DialogDescription>
        </DialogHeader>
        <form
          id="change-folder"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <Input
            autoFocus
            aria-label="Folder path"
            className="font-mono"
            placeholder={sourcePathPlaceholder(instance.source_type, docker)}
            value={typed}
            onChange={(e) => {
              setTyped(e.target.value);
              setProblem(null);
            }}
          />
        </form>
        {problem && (
          <p role="alert" className="rounded-md bg-[var(--fail-soft)] p-2 text-sm text-[var(--fail)]">
            {problem.message}
            {problem.existingInstanceId && (
              <>
                {" "}
                <Link to={`/instances/${problem.existingInstanceId}`} className="underline" onClick={onClose}>
                  Open it
                </Link>
              </>
            )}
          </p>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form="change-folder" disabled={path === null || change.isPending}>
            Change folder
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
