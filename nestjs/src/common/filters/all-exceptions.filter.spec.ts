import { ArgumentsHost, BadRequestException, Logger } from '@nestjs/common';
import type { Request, Response } from 'express';
import multer from 'multer';
import { AllExceptionsFilter } from './all-exceptions.filter.js';

interface MockResponse {
  headersSent: boolean;
  status: ReturnType<typeof vi.fn>;
  json: ReturnType<typeof vi.fn>;
}

function createHost(response: MockResponse): ArgumentsHost {
  return {
    switchToHttp: () => ({
      getResponse: () => response as unknown as Response,
      getRequest: () =>
        ({ method: 'POST', url: '/api/jobs' }) as unknown as Request,
    }),
  } as unknown as ArgumentsHost;
}

function createResponse(): MockResponse {
  const response: MockResponse = {
    headersSent: false,
    status: vi.fn(),
    json: vi.fn(),
  };
  response.status.mockReturnValue(response);
  return response;
}

describe('AllExceptionsFilter', () => {
  it('keeps the explicit error code and message', () => {
    const filter = new AllExceptionsFilter();
    const response = createResponse();

    filter.catch(
      new BadRequestException({
        code: 'INVALID_SOURCE',
        message: 'Sertakan tepat satu sumber video.',
      }),
      createHost(response),
    );

    expect(response.status).toHaveBeenCalledWith(400);
    expect(response.json).toHaveBeenCalledWith({
      success: false,
      error: {
        code: 'INVALID_SOURCE',
        message: 'Sertakan tepat satu sumber video.',
      },
    });
  });

  it('joins validation messages', () => {
    const filter = new AllExceptionsFilter();
    const response = createResponse();

    filter.catch(
      new BadRequestException({
        message: ['page minimal 1.', 'limit maksimal 100.'],
      }),
      createHost(response),
    );

    expect(response.json).toHaveBeenCalledWith({
      success: false,
      error: {
        code: 'VALIDATION_ERROR',
        message: 'page minimal 1., limit maksimal 100.',
      },
    });
  });

  it('maps Multer file size errors to 413', () => {
    const filter = new AllExceptionsFilter();
    const response = createResponse();

    filter.catch(
      new multer.MulterError('LIMIT_FILE_SIZE'),
      createHost(response),
    );

    expect(response.status).toHaveBeenCalledWith(413);
    expect(response.json).toHaveBeenCalledWith({
      success: false,
      error: {
        code: 'FILE_TOO_LARGE',
        message: 'Ukuran file melebihi batas maksimal.',
      },
    });
  });

  it('hides unexpected errors behind a generic 500 response', () => {
    const filter = new AllExceptionsFilter();
    const response = createResponse();
    const logger = vi
      .spyOn(Logger.prototype, 'error')
      .mockImplementation(() => undefined);

    filter.catch(new Error('database password leaked'), createHost(response));

    expect(response.status).toHaveBeenCalledWith(500);
    expect(response.json).toHaveBeenCalledWith({
      success: false,
      error: {
        code: 'INTERNAL_ERROR',
        message: 'Terjadi kesalahan pada server.',
      },
    });
    expect(logger).toHaveBeenCalled();

    logger.mockRestore();
  });

  it('does not write a response after headers were sent', () => {
    const filter = new AllExceptionsFilter();
    const response = createResponse();
    response.headersSent = true;
    const logger = vi
      .spyOn(Logger.prototype, 'error')
      .mockImplementation(() => undefined);

    filter.catch(new Error('stream failed'), createHost(response));

    expect(response.status).not.toHaveBeenCalled();
    expect(response.json).not.toHaveBeenCalled();

    logger.mockRestore();
  });
});
