import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { definitions, errorMessage } from '../api/client';
import type { BlueprintApplyResult, TeamBlueprint } from '../api/types';
import { useToast } from '../state/AppState';
import { targetHref } from '../lib/format';
import BlueprintCard from './BlueprintCard';

interface BlueprintPanelProps {
  blueprint: TeamBlueprint;
  /** When true, a successful apply navigates straight to the created hive or workflow. */
  navigateOnApply?: boolean;
  onApplied?: (result: BlueprintApplyResult) => void;
}

/**
 * Stateful wrapper around BlueprintCard: the user can edit the draft in place,
 * and the (edited) blueprint is sent to POST /consultant/blueprints/apply.
 */
export default function BlueprintPanel({ blueprint, navigateOnApply = false, onApplied }: BlueprintPanelProps) {
  const toast = useToast();
  const navigate = useNavigate();
  const [applyingMode, setApplyingMode] = useState<'hive' | 'workflow' | null>(null);
  const [applied, setApplied] = useState<BlueprintApplyResult | null>(null);
  const [applyError, setApplyError] = useState<string | null>(null);

  const handleApply = async (mode: 'hive' | 'workflow', edited: TeamBlueprint) => {
    setApplyingMode(mode);
    setApplyError(null);
    try {
      const result = await definitions.applyBlueprint(edited, mode);
      setApplied(result);
      toast.success(`Created ${result.kind === 'workflow' ? 'workflow' : 'hive'}${result.name ? ` — ${result.name}` : ''}`);
      onApplied?.(result);
      if (navigateOnApply) navigate(targetHref(result.kind === 'workflow' ? 'workflow' : 'hive', result.id));
    } catch (err) {
      const message = errorMessage(err);
      setApplyError(message);
      toast.error(message);
    } finally {
      setApplyingMode(null);
    }
  };

  return (
    <BlueprintCard
      blueprint={blueprint}
      onApply={handleApply}
      applyingMode={applyingMode}
      applied={applied}
      applyError={applyError}
    />
  );
}
