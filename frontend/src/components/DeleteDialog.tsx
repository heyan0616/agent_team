import { useEffect, useState } from 'react';
import { Trash2, TriangleAlert } from 'lucide-react';
import { api, errorDetails, errorMessage, isConflict } from '../api/client';
import { Button, Callout, JsonBlock, Modal } from './ui';
import { useToast } from '../state/AppState';

interface DeleteDialogProps {
  open: boolean;
  endpoint: string;
  name: string;
  entityLabel?: string;
  onClose: () => void;
  onDeleted: () => void;
}

/**
 * Shared destructive confirmation. A 409 response means something references
 * this item: we surface the details and only then offer a forced delete.
 */
export default function DeleteDialog({ open, endpoint, name, entityLabel = 'item', onClose, onDeleted }: DeleteDialogProps) {
  const toast = useToast();
  const [busy, setBusy] = useState<null | 'delete' | 'force'>(null);
  const [conflict, setConflict] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [details, setDetails] = useState<unknown>(null);

  useEffect(() => {
    if (!open) return;
    setBusy(null);
    setConflict(false);
    setError(null);
    setDetails(null);
  }, [open, endpoint]);

  const runDelete = async (force: boolean) => {
    setBusy(force ? 'force' : 'delete');
    setError(null);
    try {
      const url = force ? `${endpoint}${endpoint.includes('?') ? '&' : '?'}force=true` : endpoint;
      await api.delete(url);
      toast.success(`${entityLabel[0].toUpperCase()}${entityLabel.slice(1)} “${name}” deleted.`);
      onDeleted();
      onClose();
    } catch (err) {
      const message = errorMessage(err);
      if (isConflict(err) && !force) {
        setConflict(true);
        setError(message);
        setDetails(errorDetails(err));
      } else {
        setConflict(false);
        setError(message);
        setDetails(errorDetails(err));
      }
    } finally {
      setBusy(null);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      size="md"
      eyebrow="Delete"
      title={conflict ? 'This item is still in use' : `Delete this ${entityLabel}?`}
      dismissible={!busy}
      footer={
        conflict ? (
          <>
            <Button variant="ghost" onClick={onClose} disabled={Boolean(busy)}>
              Cancel
            </Button>
            <Button variant="danger" icon={Trash2} loading={busy === 'force'} disabled={Boolean(busy) && busy !== 'force'} onClick={() => void runDelete(true)}>
              Delete anyway
            </Button>
          </>
        ) : (
          <>
            <Button variant="ghost" onClick={onClose} disabled={Boolean(busy)}>
              Cancel
            </Button>
            <Button variant="danger" icon={Trash2} loading={busy === 'delete'} onClick={() => void runDelete(false)}>
              Delete {entityLabel}
            </Button>
          </>
        )
      }
    >
      {conflict ? (
        <>
          <Callout tone="danger" title="Crewvane blocked this delete to protect dependent work" icon={TriangleAlert}>
            {error}
          </Callout>
          {details ? <JsonBlock label="What depends on this item" value={details} defaultOpen /> : null}
          <p className="field-note">
            Remove the references above and try again, or delete anyway to break the links. Deleting anyway cannot be undone.
          </p>
        </>
      ) : (
        <>
          <p className="modal-lede">
            You are about to permanently delete <strong>{name}</strong>. This cannot be undone.
          </p>
          <Callout tone="warning" icon={TriangleAlert}>
            If other definitions depend on this {entityLabel}, Crewvane will block the delete and show you what still uses it.
          </Callout>
          {error ? (
            <>
              <Callout tone="danger" title="Delete failed">
                {error}
              </Callout>
              {details ? <JsonBlock label="Error details" value={details} defaultOpen /> : null}
            </>
          ) : null}
        </>
      )}
    </Modal>
  );
}
