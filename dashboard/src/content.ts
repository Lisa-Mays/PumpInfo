// the words of the about pages. the phone app's text, with the desktop's
// screens and schedule. keep it in step with the code it describes
// (pump_estimator, trend.ts, glucose.ts, tandem_poller)

export interface InfoSection {
  title: string;
  body: string;
}

export const ABOUT_THE_NUMBERS: InfoSection[] = [
  {
    title: 'Where the data comes from',
    body: 'The pump data comes from your Tandem Source account: the pump\'s own log of insulin delivery, its settings and status, '
      + 'and the CGM readings the pump receives. PumpDash reads it with your own Tandem sign-in and never sends anything to your pump. '
      + 'If you connect Dexcom Share (optional), glucose comes from Dexcom instead, with the pump\'s readings as the backup.',
  },
  {
    title: 'How current it is',
    body: 'The pump sends its log to Tandem Source about once an hour, or around every 5 minutes once Sugarmate is linked to your '
      + 'Tandem Source account. PumpDash checks Tandem around every 5 minutes while it is running. Every value is as old as the '
      + 'pump\'s last upload, and the bottom of Home says when that was ("Pump data 4m ago"). It turns yellow, then red, as uploads '
      + 'stop arriving, and pump values dim once they are no longer current.',
  },
  {
    title: 'Glucose and trend arrow',
    body: 'With Dexcom Share connected, glucose readings reach PumpDash within about a minute of the sensor. Without it, they are '
      + 'the CGM values recorded by the pump, which arrive with each pump upload and can be about 10 minutes old. The trend arrow '
      + 'is worked out by PumpDash from the last 15 minutes of readings, using the standard CGM rates of 1, 2 and 3 mg/dL per '
      + 'minute, so it can differ from the arrow in the CGM app.',
  },
  {
    title: 'Insulin on board',
    body: 'IOB is always the pump\'s own number, exactly as it last reported it. PumpDash never estimates or adjusts it. Its colour '
      + 'says how old that report is: green up to 10 minutes, yellow after 10, red after 15. An old IOB does not include insulin '
      + 'delivered since, and some of it has already been used. The pump reports IOB every 10 minutes while it is above 0, but '
      + 'only hourly at 0, and reports again as soon as it rises; so an IOB of 0 with no bolus since counts as current while the '
      + 'pump data is.',
  },
  {
    title: 'Insulin remaining',
    body: 'PumpDash cannot read the cartridge. Insulin remaining is calculated from the last cartridge fill minus the insulin the '
      + 'pump has logged since. Once the pump data is more than 10 minutes old it is also run forward at the current basal rate, '
      + 'and its tooltip says it is an estimate.',
  },
  {
    title: 'Time in range and average',
    body: 'Both use the last 24 hours of readings and the high and low limits from the pump\'s settings (70 to 180 mg/dL when none '
      + 'are set). They are shown only when at least 3 hours of readings are available.',
  },
  {
    title: 'Not a medical device',
    body: 'PumpDash has not been reviewed or approved by the FDA or by Tandem Diabetes Care. Values can be delayed, missing or '
      + 'estimated. Never use it to decide on insulin doses or treatment; check the pump or CGM itself and follow your healthcare '
      + 'team\'s advice.',
  },
];

export const ACKNOWLEDGMENTS_TITLE = 'Special Thanks';

/** Hopes's words, the same on every PumpDash */
export const ACKNOWLEDGMENTS: string[] = [
  'PumpDash started as a personal project inspired by my daughter and grew into something I wanted to share with other families.',
  'I couldn\'t have gotten here without the people who supported me along the way.',
  'To my husband: Thank you for keeping me fed by delivering food to my desk during all the countless hours I was working on this. I\'m pretty sure some days I wouldn\'t have remembered to eat otherwise.',
  'To my sister-in-law: Thank you for all your encouragement, support, and for always believing in what I was working on. It meant more than you know.',
  'To my brother and niece: Thank you for being my beta testers, trying things out, finding bugs, and helping me make PumpDash better before sharing it with the world.',
  'And to my daughter: You\'re the reason PumpDash exists. What started as a way to make our own lives a little easier became something I hope will help other families, too.',
  'Thank you all for being part of this journey. <3',
];

/** open-source work PumpDash builds on */
export const CREDITS: InfoSection[] = [
  {
    title: 'tconnectsync',
    body: 'The pump\'s event log was decoded with jwoglom\'s tconnectsync as the reference. Thank you for the years of work that '
      + 'made reading Tandem data possible.',
  },
];
