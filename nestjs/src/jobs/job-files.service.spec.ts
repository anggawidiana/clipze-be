import { BadRequestException } from '@nestjs/common';
import { join } from 'node:path';
import { JobFilesService } from './job-files.service.js';

const JOB_ID = 'a1b2c3d4e5f6';

describe('JobFilesService', () => {
  const service = new JobFilesService();

  it('accepts a plain file name', () => {
    expect(service.assertStoredFileName('clip-01.mp4')).toBe('clip-01.mp4');
  });

  it.each(['', '.', '..', '../escape.mp4', 'nested/clip.mp4'])(
    'rejects an unsafe file name: %j',
    (fileName) => {
      expect(() => service.assertStoredFileName(fileName)).toThrow(
        BadRequestException,
      );
    },
  );

  it('resolves a file inside the Job directory', () => {
    const resolved = service.resolveJobFile(JOB_ID, 'clip-01.mp4');

    expect(resolved.endsWith(join('jobs', JOB_ID, 'clip-01.mp4'))).toBe(true);
    expect(resolved).toBe(join(service.jobsDir, JOB_ID, 'clip-01.mp4'));
  });
});
