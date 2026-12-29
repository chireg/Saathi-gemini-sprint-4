import React from "react";
import { Button, Card } from "../ui";
import { AlertCircleIcon } from "./Icons";

interface ErrorEmptyScreenProps {
  title?: string;
  message: string;
  recoveryLabel?: string;
  onRecover: () => void;
}

export const ErrorEmptyScreen: React.FC<ErrorEmptyScreenProps> = ({
  title = "Something went quiet for a moment",
  message,
  recoveryLabel = "Try again",
  onRecover,
}) => (
  <Card
    as="section"
    variant="default"
    radius="xl"
    padding="lg"
    className="status-screen status-screen-calm"
    role="alert"
    data-testid="error-empty-screen"
  >
    <div className="status-icon-circle is-muted" aria-hidden="true">
      <AlertCircleIcon size={30} />
    </div>
    <h2 className="status-screen-title">{title}</h2>
    <p className="status-screen-body">{message}</p>
    <div className="status-screen-actions">
      <Button variant="primary" size="lg" onClick={onRecover}>
        {recoveryLabel}
      </Button>
    </div>
  </Card>
);
