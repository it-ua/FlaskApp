// Alpine.js components. The CSP build runs no inline code, so every component is registered here by name.
document.addEventListener("alpine:init", () => {
  // A read-only field with a button that copies its value (x-ref="field")
  Alpine.data("copyField", () => ({
    // The Clipboard API exists only on HTTPS and localhost; elsewhere the field is selected for Ctrl+C
    supported: Boolean(navigator.clipboard),
    copied: false,

    select() {
      this.$refs.field.select();
    },

    async copy() {
      await navigator.clipboard.writeText(this.$refs.field.value);
      this.copied = true;
      setTimeout(() => {
        this.copied = false;
      }, 2000);
    },
  }));
});
