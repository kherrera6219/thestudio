"use client";

import { useState } from "react";

import { OperatorUnlockForm } from "../../components/operator-unlock-form";
import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { SystemMessage } from "../../components/status";
import { AppearancePanel } from "./appearance-panel";
import { BackupPanel } from "./backup-panel";
import { DataCarePanel } from "./data-care-panel";
import { KeyForm } from "./key-form";
import { isRoleKey } from "./key-rows";
import { KeysPanel } from "./keys-panel";
import { MainModelPanel } from "./main-model-panel";
import { MediaCleanupPanel } from "./media-cleanup-panel";
import { NotificationsPanel } from "./notifications-panel";
import { SettingsCheckPanel } from "./settings-check-panel";
import { StudioProvidersPanel } from "./studio-providers-panel";
import { SupportPanel } from "./support-panel";
import { UpdatesPanel } from "./updates-panel";
import { useKeys } from "./use-keys";

export default function SettingsPage() {
  const { rows, mainModel, problem, loadError, offline, reload } = useKeys();
  // `times` counts the openings, so that a form opened again starts empty.
  const [form, setForm] = useState({ slotId: "", times: 0, open: false });
  const configured = form.open ? rows.find((row) => row.slotId === form.slotId) : undefined;

  function closeForm() {
    // Back to where the person was, unless they have moved on since.
    const focused = document.activeElement;
    if (focused === document.body || document.getElementById("vault-edit-panel")?.contains(focused)) {
      document.getElementById(`configure-${form.slotId}`)?.focus();
    }
    setForm((current) => ({ ...current, open: false }));
  }

  return (
    <div className="page shell-page">
      <PageHeader title="Settings" description="Look, provider keys, models and maintenance." />

      {offline && (
        <SystemMessage tone="warning" title="The studio is not running">
          You can still set keys: the roles listed here are the ones built into the console. Click
          Refresh under API keys when the studio runs again.
        </SystemMessage>
      )}

      <AppearancePanel />

      <OperatorUnlockForm />

      <Panel title="Settings file" description="Change these in the settings file, then restart the studio.">
        <p className="help-text">
          Desktop app: edit <code>%APPDATA%\theStudio Console\backend.env</code>. Docker: edit the repository{" "}
          <code>.env</code>.
        </p>
      </Panel>

      <KeysPanel
        rows={rows}
        selectedId={form.slotId || rows[0]?.slotId || ""}
        loadError={offline ? null : loadError}
        problem={problem}
        onRefresh={() => void reload()}
        onConfigure={(slotId) => setForm(({ times }) => ({ slotId, times: times + 1, open: true }))}
      />

      {configured && (
        <KeyForm
          key={`${form.slotId}-${form.times}`}
          row={configured}
          roleRows={rows.filter((row) => isRoleKey(row.slotId))}
          onChanged={reload}
          onClose={closeForm}
        />
      )}

      <MainModelPanel current={mainModel} onChanged={reload} />

      <StudioProvidersPanel title="Media providers" />

      <UpdatesPanel title="Updates" />

      <BackupPanel title="Backups" />
      <MediaCleanupPanel title="Finished films" />

      <DataCarePanel title="Your data" />

      <SettingsCheckPanel title="Settings check" />

      <NotificationsPanel title="Windows notifications" />
      <SupportPanel title="Support file" />

      {/* So that the last panel clears the bar at the bottom of the window. */}
      <div style={{ height: "56px" }} aria-hidden="true" />
    </div>
  );
}
