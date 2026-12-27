import {
  createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode,
} from "react";
import {
  Button, Calendar, CalendarCell, CalendarGrid, CalendarGridBody, CalendarGridHeader,
  CalendarHeaderCell, DateInput, DatePicker, DateSegment, Dialog, Group, Heading,
  I18nProvider, Input, ListBox, ListBoxItem, Modal, ModalOverlay, NumberField, Popover,
  Select as AriaSelect, SelectValue, TimeField as AriaTimeField,
} from "react-aria-components";
import { parseDate, parseTime } from "@internationalized/date";
import { locale, t } from "../i18n";
import { Icon } from "./Icon";
import "./controls.css";

interface FieldProps {
  "aria-label"?: string;
  className?: string;
  disabled?: boolean;
  name?: string;
}

interface Option {
  value: string | number;
  label: string;
  disabled?: boolean;
}

export function Select({ value, options, onChange, disabled, name, className = "", ...label }: FieldProps & {
  value: string | number;
  options: readonly Option[];
  onChange: (value: string) => void;
}) {
  return (
    <AriaSelect {...label} name={name} className={`ui-select ${className}`} isDisabled={disabled || !options.length}
      value={String(value)} onChange={key => { if (key !== null) onChange(String(key)); }}>
      <Button className="ui-field ui-select-button">
        <SelectValue className="ui-select-value" />
        <Icon name="chevron" size={15} />
      </Button>
      <Popover className="ui-popover ui-menu" placement="bottom start" offset={6}>
        <ListBox className="ui-listbox">
          {options.map(option => (
            <ListBoxItem key={option.value} id={String(option.value)} textValue={option.label}
              isDisabled={option.disabled} className="ui-option">
              {({ isSelected }) => <>
                <span>{option.label}</span>
                {isSelected && <Icon name="check" size={15} />}
              </>}
            </ListBoxItem>
          ))}
        </ListBox>
      </Popover>
    </AriaSelect>
  );
}

function Segments() {
  return (
    <DateInput className="ui-segments">
      {segment => <DateSegment className="ui-segment" segment={segment} />}
    </DateInput>
  );
}

interface DateProps extends FieldProps {
  value: string;
  onChange: (value: string) => void;
  min?: string;
  max?: string;
  required?: boolean;
}

export function DateField({ value, onChange, min, max, name, disabled, required, className = "", ...label }: DateProps) {
  return (
    <DatePicker {...label} name={name} isDisabled={disabled} isRequired={required}
      className={`ui-date ${className}`} value={value ? parseDate(value) : null}
      minValue={min ? parseDate(min) : undefined} maxValue={max ? parseDate(max) : undefined}
      onChange={date => onChange(date?.toString() ?? "")}>
      <Group className="ui-field ui-date-group">
        <Segments />
        <Button className="ui-picker-button"><Icon name="calendar" /></Button>
      </Group>
      <Popover className="ui-popover" placement="bottom start" offset={6}>
        <Dialog className="ui-calendar-dialog">
          <Calendar className="ui-calendar">
            <header>
              <Button slot="previous" className="ui-picker-button"><Icon name="prev" /></Button>
              <Heading />
              <Button slot="next" className="ui-picker-button"><Icon name="next" /></Button>
            </header>
            <CalendarGrid>
              <CalendarGridHeader>
                {day => <CalendarHeaderCell>{day}</CalendarHeaderCell>}
              </CalendarGridHeader>
              <CalendarGridBody>
                {date => <CalendarCell date={date} className="ui-day" />}
              </CalendarGridBody>
            </CalendarGrid>
          </Calendar>
        </Dialog>
      </Popover>
    </DatePicker>
  );
}

export function TimeField({ value, onChange, disabled, name, ...label }: FieldProps & {
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <AriaTimeField {...label} name={name} className="ui-field ui-time" isDisabled={disabled}
      hourCycle={24} granularity="minute" value={value ? parseTime(value) : null}
      onChange={time => onChange(time?.toString().slice(0, 5) ?? "")}>
      <Icon name="clock" size={16} />
      <Segments />
    </AriaTimeField>
  );
}

export function Stepper({ value, onChange, min, max, disabled, ...label }: FieldProps & {
  value: number;
  min: number;
  max: number;
  onChange: (value: number) => void;
}) {
  return (
    <NumberField {...label} className="ui-stepper" value={value} onChange={onChange}
      minValue={min} maxValue={max} isDisabled={disabled}>
      <Group className="ui-field">
        <Button className="ui-picker-button" slot="decrement">−</Button>
        <Input />
        <Button className="ui-picker-button" slot="increment">+</Button>
      </Group>
    </NumberField>
  );
}

interface Confirmation {
  title: string;
  message: string;
  action: string;
}

type Ask = (request: Confirmation) => Promise<boolean>;
const ConfirmContext = createContext<Ask | null>(null);

export function useConfirm() {
  const ask = useContext(ConfirmContext);
  if (!ask) throw new Error("Missing ControlsProvider");
  return ask;
}

export function ControlsProvider({ children }: { children: ReactNode }) {
  const [request, setRequest] = useState<Confirmation | null>(null);
  const pending = useRef<((answer: boolean) => void) | null>(null);
  const ask = useCallback<Ask>(question => new Promise(resolve => {
    pending.current?.(false);
    pending.current = resolve;
    setRequest(question);
  }), []);
  useEffect(() => () => pending.current?.(false), []);

  function finish(answer: boolean) {
    pending.current?.(answer);
    pending.current = null;
    setRequest(null);
  }

  return (
    <I18nProvider locale={locale}>
      <ConfirmContext value={ask}>
        {children}
        <ModalOverlay className="ui-backdrop" isDismissable isOpen={!!request}
          onOpenChange={open => { if (!open) finish(false); }}>
          <Modal className="ui-modal">
            <Dialog role="alertdialog" aria-describedby="confirmation-message">
              <Heading slot="title">{request?.title}</Heading>
              <p id="confirmation-message">{request?.message}</p>
              <div className="ui-modal-actions">
                <Button className="btn" autoFocus onPress={() => finish(false)}>{t("Cancel", "取消")}</Button>
                <Button className="btn ui-destructive" onPress={() => finish(true)}>{request?.action}</Button>
              </div>
            </Dialog>
          </Modal>
        </ModalOverlay>
      </ConfirmContext>
    </I18nProvider>
  );
}
