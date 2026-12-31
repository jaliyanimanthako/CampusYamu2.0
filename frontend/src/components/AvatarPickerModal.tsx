import { useState } from "react";
import { postSetAvatar } from "../api/client.ts";
import {
  getLocalAuthToken,
  getSupabase,
  setLocalAuthSession,
} from "../auth/supabase.ts";
import { AnimalAvatar, AVATARS, saveAvatar, type AvatarId } from "./AnimalAvatar.tsx";
import { cx } from "../styles/tiles/cx.ts";

const c = cx();

interface AvatarPickerModalProps {
  initialAvatar?: AvatarId;
  onSaved: (avatar: AvatarId) => void;
  onToast: (msg: string) => void;
}

export function AvatarPickerModal({
  initialAvatar = "fox",
  onSaved,
  onToast,
}: AvatarPickerModalProps) {
  const [selected, setSelected] = useState<AvatarId>(initialAvatar);
  const [busy, setBusy] = useState(false);

  const handleConfirm = async () => {
    setBusy(true);
    try {
      const sb = getSupabase();
      if (sb) {
        const { error } = await sb.auth.updateUser({
          data: { avatar: selected, avatar_locked: true },
        });
        if (error) {
          onToast(error.message);
          return;
        }
      } else {
        const token = getLocalAuthToken();
        if (token) {
          const updatedUser = await postSetAvatar(selected);
          setLocalAuthSession(token, updatedUser);
        }
      }
      saveAvatar(selected);
      onSaved(selected);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Could not save avatar");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={c("tk veil")} role="dialog" aria-modal="true" aria-labelledby="av-modal-title">
      <div className={c("pop")}>
        <h2 id="av-modal-title">
          Choose your <em>avatar.</em>
        </h2>
        <p className={c("muted")}>Pick your animal friend now. It cannot be changed later.</p>
        <div className={c("avs")} role="group" aria-label="Choose your animal avatar">
          {AVATARS.map((av) => (
            <button key={av.id} type="button" aria-pressed={selected === av.id} onClick={() => setSelected(av.id)}>
              <AnimalAvatar id={av.id} size={48} />
              {av.label}
            </button>
          ))}
        </div>
        <button type="button" className={c("btn")} disabled={busy} onClick={() => void handleConfirm()}>
          {busy ? "Saving…" : "Save and continue"} <i aria-hidden="true">→</i>
        </button>
      </div>
    </div>
  );
}
