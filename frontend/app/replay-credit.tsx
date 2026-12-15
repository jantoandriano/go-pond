export function ReplayCredit() {
  return (
    <p className="note">
      Replayed data: real readings from a catfish pond in Nigeria, July 2021, shown with new dates
      and the same clock times. Ten recorded days repeat, so values can jump where they restart.
      Reduced to one reading per minute; the oxygen sensor is noisy. Source:{" "}
      <a href="https://www.kaggle.com/datasets/ogbuokiriblessing/sensor-based-aquaponics-fish-pond-datasets">
        Ogbuokiri and others
      </a>
      , <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.
    </p>
  );
}
