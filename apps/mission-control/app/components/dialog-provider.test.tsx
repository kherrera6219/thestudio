import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { DialogProvider, useConfirm } from "./dialog-provider";

const answered = vi.fn<(yes: boolean) => void>();

function DeleteButton({ words = {} }: { words?: object }) {
  const confirm = useConfirm();
  return (
    <button onClick={() => void confirm({ title: "Delete it?", message: "It is gone for good.", ...words }).then(answered)}>
      Delete
    </button>
  );
}

async function ask(words?: object) {
  render(
    <DialogProvider>
      <DeleteButton words={words} />
    </DialogProvider>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Delete" }));
  return screen.getByRole("dialog", { name: "Delete it?" });
}

describe("the confirm dialog", () => {
  it("answers yes only when the person confirms, and gives the focus back", async () => {
    const dialog = await ask({ confirmText: "Delete for good", dangerous: true });
    expect(dialog).toHaveTextContent("It is gone for good.");
    const yes = screen.getByRole("button", { name: "Delete for good" });
    expect(yes).toHaveFocus();
    await userEvent.click(yes);
    expect(answered).toHaveBeenCalledExactlyOnceWith(true);
    expect(dialog).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete" })).toHaveFocus();
  });

  it.each([
    ["the Cancel button", () => userEvent.click(screen.getByRole("button", { name: "Cancel" }))],
    ["Escape", () => userEvent.keyboard("{Escape}")],
    ["a click beside it", () => userEvent.click(screen.getByRole("presentation"))],
  ])("answers no to %s", async (_way, leave) => {
    const dialog = await ask();
    await userEvent.click(dialog);
    expect(answered).not.toHaveBeenCalled();
    await leave();
    expect(answered).toHaveBeenCalledExactlyOnceWith(false);
    expect(dialog).not.toBeInTheDocument();
  });

  it("keeps the Tab key inside", async () => {
    await ask({ confirmText: "Yes", cancelText: "No" });
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "No" })).toHaveFocus();
    await userEvent.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Yes" })).toHaveFocus();
  });

  it("can't be asked outside the provider", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    expect(() => render(<DeleteButton />)).toThrow("within a DialogProvider");
    vi.mocked(console.error).mockRestore();
  });
});
