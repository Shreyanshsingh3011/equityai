'use client';
export default function Error({ reset }: { reset: () => void }) {
  return (
    <div style={{ padding: 40, fontFamily: 'Arial' }}>
      <h1>This view could not be loaded.</h1>
      <p>Please retry. Your saved data remains on the API.</p>
      <button onClick={reset}>Try again</button>
    </div>
  );
}
