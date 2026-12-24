import assert from 'node:assert/strict';
import test from 'node:test';
import { resolveGateBannerModel } from './gatePromptUtils.js';

test('returns null when session is not WAITING', () => {
  assert.equal(resolveGateBannerModel({ status: 'IDLE' }), null);
  assert.equal(resolveGateBannerModel({ status: 'THINKING' }), null);
});

test('maps OpenCode question wizard to digit choice cards, descriptions, write-in, and tab/dismiss actions', () => {
  const ocq = resolveGateBannerModel({
    status: 'WAITING',
    vessel: 'opencode',
    gate_info: {
      kind: 'opencode_question',
      title: 'OpenCode Question (2 tabs)',
      confirm_step: false,
      multi_select: false,
      write_in_active: false,
      tabs: ['Integration surface', 'Live sign-in', 'Confirm'],
      question: 'Can you sign in to Grok Bot on Windows 11 now?',
      details: [],
      options: [
        {
          key: '1',
          label: 'Signing in now',
          description: 'You will sign in and create a test Bot + webhook.',
          selected: false,
          checked: false,
          is_write_in: false,
        },
        {
          key: '2',
          label: 'Build + mock test first',
          description: 'Implement and cover with TDD + local mock tests.',
          selected: false,
          checked: false,
          is_write_in: false,
        },
        {
          key: '3',
          label: 'Install only for now',
          description: 'Stop after installation.',
          selected: false,
          checked: false,
          is_write_in: false,
        },
        {
          key: '4',
          label: 'Type your own answer',
          description: '',
          selected: false,
          checked: false,
          is_write_in: true,
        },
      ],
    },
  });
  assert.equal(ocq.kind, 'opencode_question');
  assert.equal(ocq.title, 'OPENCODE QUESTION (2 TABS)');
  assert.equal(ocq.optionCards.length, 4);
  assert.deepEqual(
    ocq.optionCards.map((o) => [o.key, o.label]),
    [
      ['1', 'Signing in now'],
      ['2', 'Build + mock test first'],
      ['3', 'Install only for now'],
      ['4', 'Type your own answer'],
    ]
  );
  assert.equal(ocq.optionCards[0].payload, '1');
  assert.equal(ocq.optionCards[0].description, 'You will sign in and create a test Bot + webhook.');
  assert.equal(ocq.optionCards[3].isWriteIn, true);
  assert.equal(ocq.optionCards[3].payload, '4');
  assert.equal(ocq.hasWriteIn, true);
  assert.deepEqual(
    ocq.actions.map((a) => [a.id, a.payload]),
    [
      ['oc-next-tab', '\t'],
      ['oc-dismiss', '\x1b'],
    ]
  );

  const review = resolveGateBannerModel({
    status: 'WAITING',
    vessel: 'opencode',
    gate_info: {
      kind: 'opencode_question',
      title: 'Review Answers',
      confirm_step: true,
      tabs: ['Checks', 'Confirm'],
      question: 'Review your answers and submit.',
      details: ['Checks: Backend pytest'],
      options: [],
    },
  });
  assert.equal(review.optionCards.length, 0);
  assert.deepEqual(
    review.actions.map((a) => [a.id, a.payload]),
    [
      ['oc-submit', '\r'],
      ['oc-prev-tab', '\x1b[Z'],
      ['oc-dismiss', '\x1b'],
    ]
  );
});

test('maps OpenCode multi-select question to toggle cards + NEXT/CONFIRM (TAB)', () => {
  const multi = resolveGateBannerModel({
    status: 'WAITING',
    vessel: 'opencode',
    gate_info: {
      kind: 'opencode_question',
      title: 'OpenCode Question',
      confirm_step: false,
      multi_select: true,
      tabs: ['Checks', 'Confirm'],
      question: 'Which checks should run? (select all that apply)',
      options: [
        { key: '1', label: 'Backend pytest', description: '', checked: true, is_write_in: false },
        { key: '2', label: 'Frontend tests', description: '', checked: false, is_write_in: false },
      ],
    },
  });
  assert.equal(multi.multiSelect, true);
  assert.equal(multi.optionCards[0].checked, true);
  assert.equal(multi.optionCards[0].payload, '1');
  assert.deepEqual(
    multi.actions.map((a) => [a.id, a.payload]),
    [
      ['oc-next-tab', '\t'],
      ['oc-dismiss', '\x1b'],
    ]
  );
});

test('maps OpenCode permission modal to Enter, Right+Enter, and Esc (never n\\r)', () => {
  const oc = resolveGateBannerModel({
    status: 'WAITING',
    gate_info: {
      kind: 'opencode_permission',
      title: 'Permission Required',
      question: 'Access external directory ~/aim-agents/aim-auditor/joshua_os',
      details: ['Patterns', '- ~/aim-agents/aim-auditor/joshua_os/*'],
    },
  });
  assert.equal(oc.question, 'Access external directory ~/aim-agents/aim-auditor/joshua_os');
  assert.equal(oc.details.length, 2);
  assert.deepEqual(
    oc.actions.map((a) => [a.label, a.payload]),
    [
      ['ALLOW ONCE', '\r'],
      ['ALLOW ALWAYS', '\x1b[C\r'],
      ['REJECT (ESC)', '\x1b'],
    ]
  );
});

test('maps Antigravity CLI ask_question single-select to direct digit keys without trailing \\r', () => {
  const agy = resolveGateBannerModel({
    status: 'WAITING',
    vessel: 'agy',
    gate_info: {
      kind: 'agy_question',
      title: 'Question 1 of 3',
      step_current: 1,
      step_total: 3,
      multi_select: false,
      write_in_active: false,
      can_go_back: false,
      can_go_next: true,
      question: 'How should we separate Charging the Throw Meter from Diving / Jumping?',
      details: [],
      options: [
        {
          key: '1',
          label: '(Recommended) Left-Click Hold = Throw Meter; Right-Click = Dive / Jump',
          selected: true,
          checked: false,
          is_write_in: false,
        },
        {
          key: '2',
          label: 'Left-Click Hold = Throw Meter; [Space] or [F] only = Dive / Jump',
          selected: false,
          checked: false,
          is_write_in: false,
        },
        {
          key: '3',
          label: 'Write-in...',
          selected: false,
          checked: false,
          is_write_in: true,
        },
      ],
    },
  });

  assert.equal(agy.kind, 'agy_question');
  assert.equal(agy.title, 'QUESTION 1 OF 3');
  assert.equal(agy.optionCards.length, 3);
  // Critical: KeyChoice1/KeyChoice2 in AGY immediately invoke handleEnter, so NO trailing \r!
  assert.equal(agy.optionCards[0].payload, '1');
  assert.equal(agy.optionCards[1].payload, '2');
  assert.equal(agy.optionCards[2].isWriteIn, true);
  assert.equal(agy.optionCards[2].payload, '3');
  assert.equal(agy.hasWriteIn, true);
  assert.equal(agy.writeInKey, '3');
  assert.deepEqual(
    agy.actions.map((a) => [a.id, a.payload]),
    [
      ['next-q', '\x1b[C'],
      ['skip-q', '\x1b'],
    ]
  );
});

test('maps Antigravity CLI multi-select ask_question with toggle cards + SUBMIT (ENTER) + BACK', () => {
  const multi = resolveGateBannerModel({
    status: 'WAITING',
    vessel: 'agy',
    gate_info: {
      kind: 'agy_question',
      title: 'Question 2 of 3',
      step_current: 2,
      step_total: 3,
      multi_select: true,
      write_in_active: false,
      can_go_back: true,
      can_go_next: true,
      question: 'Which checks should run?',
      options: [
        { key: '1', label: 'pytest', selected: false, checked: true, is_write_in: false },
        { key: '2', label: 'oxlint', selected: true, checked: false, is_write_in: false },
      ],
    },
  });

  assert.equal(multi.multiSelect, true);
  assert.equal(multi.optionCards[0].checked, true);
  assert.equal(multi.optionCards[0].payload, '1');
  assert.deepEqual(
    multi.actions.map((a) => [a.id, a.payload]),
    [
      ['submit-multi', '\r'],
      ['prev-q', '\x1b[D'],
      ['next-q', '\x1b[C'],
      ['skip-q', '\x1b'],
    ]
  );
});

test('maps numbered_choice with direct_digit vs line-buffered \\r and standard y/n fallback', () => {
  const numLine = resolveGateBannerModel({
    status: 'WAITING',
    gate_info: {
      kind: 'numbered_choice',
      question: 'Run command?',
      details: [],
      options: [
        { key: '1', label: 'Yes' },
        { key: '2', label: 'No' },
      ],
    },
  });
  assert.equal(numLine.actions[0].payload, '1\r');
  assert.equal(numLine.actions[1].payload, '2\r');
  assert.equal(numLine.actions[2].payload, '\x1b');

  const numDirect = resolveGateBannerModel({
    status: 'WAITING',
    gate_info: {
      kind: 'numbered_choice',
      direct_digit: true,
      question: 'Run this command?',
      details: [],
      options: [
        { key: '1', label: 'Allow once' },
        { key: '2', label: 'Reject' },
      ],
    },
  });
  assert.equal(numDirect.actions[0].payload, '1');
  assert.equal(numDirect.actions[1].payload, '2');

  const yn = resolveGateBannerModel({
    status: 'WAITING',
    preview: 'GATE: Merge branch? (yes/no):',
    gate_info: null,
  });
  assert.equal(yn.question, 'Merge branch? (yes/no):');
  assert.equal(yn.actions[0].payload, 'y\r');
  assert.equal(yn.actions[1].payload, 'n\r');
});

test('maps cursor_list (/rewind picker) to arrow-delta optionCards + Up/Down/Select/Cancel actions (#401)', () => {
  const rewind = resolveGateBannerModel({
    status: 'WAITING',
    vessel: 'agy',
    gate_info: {
      kind: 'cursor_list',
      title: 'Rewind Conversation',
      question: 'Select a turn or checkpoint to rewind to:',
      details: [],
      selected_index: 2,
      options: [
        { key: '1', index: 0, label: '5m ago  Initial bootstrap', selected: false, disabled: false },
        { key: '2', index: 1, label: '3m ago  Cleared turn', selected: false, disabled: true },
        { key: '3', index: 2, label: '1m ago  Fix the rewind popup', selected: true, disabled: false },
      ],
    },
  });
  assert.equal(rewind.kind, 'cursor_list');
  assert.equal(rewind.title, 'REWIND CONVERSATION');
  assert.equal(rewind.optionCards.length, 3);
  assert.equal(rewind.optionCards[0].payload, '\x1b[A\x1b[A\r');
  assert.equal(rewind.optionCards[1].disabled, true);
  assert.equal(rewind.optionCards[2].selected, true);
  assert.equal(rewind.optionCards[2].payload, '\r');
  assert.deepEqual(
    rewind.actions.map((a) => [a.id, a.payload]),
    [
      ['cursor-up', '\x1b[A'],
      ['cursor-down', '\x1b[B'],
      ['cursor-select', '\r'],
      ['cursor-cancel', '\x1b'],
    ]
  );
});
