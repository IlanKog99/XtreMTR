<script>
  // Number entry with Adwaita-style stepper arrows, matching the Python QSpinBox.
  // The webview's own up/down spinner is hidden in app.css; these two buttons
  // step the field through its native stepUp/stepDown (which honour min/max/step)
  // and then fire input+change so both bind:value and onchange handlers react.
  let { value = $bindable(), ...rest } = $props();
  let input = $state(null);

  function step(dir) {
    if (!input || rest.disabled) return;
    if (dir > 0) input.stepUp();
    else input.stepDown();
    value = input.value === "" ? value : Number(input.value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }
</script>

<div class="spin">
  <input bind:this={input} type="number" bind:value {...rest} />
  <span class="spin-btns" aria-hidden="true">
    <button type="button" class="spin-up" tabindex="-1" aria-label="Increase" disabled={rest.disabled} onclick={() => step(1)}></button>
    <button type="button" class="spin-down" tabindex="-1" aria-label="Decrease" disabled={rest.disabled} onclick={() => step(-1)}></button>
  </span>
</div>
