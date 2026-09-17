import { useState } from "react";
import { api } from "../api/client";
import type { Contact, ContactInput, RelationshipType } from "../api/types";

// One person, typed in -- or corrected.
//
// Capture used to be paste-only: a block of alumni-search results in, contacts
// out. That covers the afternoon on LinkedIn and misses the recruiter you spoke
// to at a career fair, which in September is most of the people worth writing
// to. And once saved, nothing about a contact could be changed, so a wrong
// company or a misread name stayed wrong in every draft written to them.
//
// Strength is the operator's own call, on purpose. It is never derived from
// message counts; a number computed from how often you wrote to someone is a
// claim about the relationship that nobody made.

const RELATIONSHIPS: { value: RelationshipType; label: string }[] = [
  { value: "met_at_event", label: "Met at an event" },
  { value: "cold", label: "Cold — haven't spoken" },
  { value: "warm_intro", label: "Warm introduction" },
  { value: "alumni", label: "Alumni" },
  { value: "referred_by", label: "Referred to me" },
];

const EMPTY: ContactInput = {
  name: "",
  company_name: null,
  role_title: null,
  relationship_type: "met_at_event",
  school: null,
  grad_year: null,
  strength: null,
  email: null,
  profile_url: null,
  notes: null,
};

function fromContact(c: Contact): ContactInput {
  return {
    name: c.name,
    company_name: c.company_name ?? null,
    role_title: c.role_title ?? null,
    relationship_type: c.relationship_type,
    school: c.school ?? null,
    grad_year: c.grad_year ?? null,
    strength: c.strength ?? null,
    email: c.email ?? null,
    profile_url: c.profile_url ?? null,
    notes: c.notes ?? null,
  };
}

export function ContactForm({
  contact,
  onSaved,
  onCancel,
}: {
  /** Present when editing; absent when adding. */
  contact?: Contact;
  onSaved: () => void | Promise<void>;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState<ContactInput>(contact ? fromContact(contact) : EMPTY);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const idBase = contact ? `lh-contact-${contact.id}` : "lh-contact-new";

  const set = <K extends keyof ContactInput>(key: K, value: ContactInput[K]) =>
    setDraft((d) => ({ ...d, [key]: value }));
  const text = (key: keyof ContactInput) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    set(key, (e.target.value.trim() === "" ? null : e.target.value) as never);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draft.name.trim()) {
      setError("A name is the one thing a contact needs.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const payload = { ...draft, name: draft.name.trim() };
      if (contact) await api.updateContact(contact.id, payload);
      else await api.createContact(payload);
      await onSaved();
    } catch (err) {
      setError(String((err as Error).message ?? err));
    } finally {
      setSaving(false);
    }
  };

  const field = "field text-xs mt-1";
  const label = "block text-2xs text-navy-500";

  return (
    <form onSubmit={save} className="card p-4 space-y-3">
      <h3 className="text-sm font-600 text-navy-900">
        {contact ? `Edit ${contact.name}` : "Add one person"}
      </h3>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <label className={label} htmlFor={`${idBase}-name`}>
          Name
          <input
            id={`${idBase}-name`}
            required
            autoFocus
            value={draft.name}
            onChange={(e) => set("name", e.target.value)}
            className={field}
          />
        </label>
        <label className={label} htmlFor={`${idBase}-rel`}>
          How you know them
          <select
            id={`${idBase}-rel`}
            value={draft.relationship_type}
            onChange={(e) => set("relationship_type", e.target.value as RelationshipType)}
            className={field}
          >
            {RELATIONSHIPS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </label>
        <label className={label} htmlFor={`${idBase}-company`}>
          Company
          <input
            id={`${idBase}-company`}
            value={draft.company_name ?? ""}
            onChange={text("company_name")}
            className={field}
          />
        </label>
        <label className={label} htmlFor={`${idBase}-role`}>
          Role
          <input
            id={`${idBase}-role`}
            value={draft.role_title ?? ""}
            onChange={text("role_title")}
            className={field}
          />
        </label>
        <label className={label} htmlFor={`${idBase}-email`}>
          Email
          <input
            id={`${idBase}-email`}
            type="email"
            value={draft.email ?? ""}
            onChange={text("email")}
            className={field}
          />
        </label>
        <label className={label} htmlFor={`${idBase}-url`}>
          Profile link
          <input
            id={`${idBase}-url`}
            type="url"
            value={draft.profile_url ?? ""}
            onChange={text("profile_url")}
            placeholder="https://"
            className={field}
          />
        </label>
        <label className={label} htmlFor={`${idBase}-school`}>
          School
          <input
            id={`${idBase}-school`}
            value={draft.school ?? ""}
            onChange={text("school")}
            className={field}
          />
        </label>
        <label className={label} htmlFor={`${idBase}-strength`}>
          How well you know them
          <select
            id={`${idBase}-strength`}
            value={draft.strength ?? ""}
            onChange={(e) => set("strength", e.target.value ? Number(e.target.value) : null)}
            className={field}
          >
            <option value="">Not set</option>
            <option value="1">1 — barely</option>
            <option value="2">2</option>
            <option value="3">3</option>
            <option value="4">4</option>
            <option value="5">5 — well</option>
          </select>
        </label>
      </div>

      <label className={label} htmlFor={`${idBase}-notes`}>
        Notes
        <textarea
          id={`${idBase}-notes`}
          value={draft.notes ?? ""}
          onChange={text("notes")}
          rows={2}
          placeholder="Where you met, what you talked about"
          className={`${field} resize-y`}
        />
      </label>

      {error && (
        <p className="text-2xs text-bad" role="alert">
          {error}
        </p>
      )}

      <div className="flex items-center gap-2">
        <button type="submit" disabled={saving} className="btn-primary text-xs">
          {saving ? "Saving…" : contact ? "Save changes" : "Add contact"}
        </button>
        <button type="button" onClick={onCancel} className="btn-ghost text-xs">
          Cancel
        </button>
      </div>
    </form>
  );
}
